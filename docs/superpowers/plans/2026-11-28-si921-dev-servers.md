# si#921 dev servers on the host Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A catalogue task `deploy:dev-servers` runs the dev servers a manifest lists as one process group on the host, and `support install` provisions uv and Node for it.

**Architecture:** `simplon/tasks/devservers.py` parses the `servers:` block, checks the host, runs each server's `prepare:`, frees ports and supervises the group. Two adapters, `simplon/adapters/uvtool.py` and `simplon/adapters/nodetool.py`, fetch pinned, checksummed releases into `build/tools`; `hosttools.install` gains their gates for the host toolchains `uv` and `node`.

**Tech Stack:** Python 3.12, `subprocess`/`signal`/`selectors`, `simplon.adapters.fetch`, `simplon.adapters.ports`, pytest, firn catalogue model (`./simplon.sh build model`).

**Spec:** `docs/superpowers/specs/2026-11-28-si921-dev-servers-design.md`

## Global Constraints

- Task coordinate `deploy:dev-servers`; parameter `servers` (a mapping name -> server). Per server: `argv` (required list of strings), `cwd` (relative path under the root, default the root), `port` (optional int), `env` (as `toolchain:run` accepts it: read `toolchain._env` and the `pass:` form in `manifest/load.py` si#492, mirror it, invent nothing), `prepare` (optional list of strings).
- Run order: refuse on the container route (`hostinstall.container_route`) naming the venv route; refuse unless `Environments.is_local()` naming the environment; probe every `argv[0]` and `prepare[0]`; run every `prepare` in manifest order in its server's `cwd`/`env` (non-zero rc: stop, name server and rc, start nothing); `ports.free` every declared port; start all servers.
- Program hint table: `uv` -> toolchain `uv`; `node`, `npm`, `npx` -> toolchain `node`. The refusal names the server, the program, and, when the table knows it, "declare `<toolchain>` in `toolchains:` (if it is not) and run `support install`".
- Each server in its own session (`start_new_session=True`), `build/tools/bin` first on its PATH, output line-prefixed `[<name>] `.
- End: first server to end, or SIGINT/SIGTERM. Others get SIGTERM to their process group, SIGKILL after `GRACE_S = 5.0`. rc: the ending server's rc, 1 if it was 0; 130 on Ctrl-C (143 on SIGTERM). Last line names who ended the run and how.
- uv: `UV_VERSION = "0.13.10"` (latest release, measured 2026-11-28), assets `uv-<target>.tar.gz` + `.sha256` from `https://github.com/astral-sh/uv/releases/download/<ver>/`. Targets: Linux `x86_64-unknown-linux-musl` / `aarch64-unknown-linux-musl` (static, any libc), macOS `aarch64-apple-darwin` / `x86_64-apple-darwin`.
- Node: version from the manifest `node: { version: "<x.y.z>" }`; `https://nodejs.org/dist/v<ver>/node-v<ver>-<os>-<arch>.tar.xz`, checksum from `SHASUMS256.txt` in the same directory; os `linux`/`darwin`, arch `x64`/`arm64`. Extracted under `build/tools/node-v<ver>/`, with `node`, `npm`, `npx` linked into `build/tools/bin`. `node` declared without `node: { version: }` is a ValueError (diagnosis).
- Host gates: SKIPPED on the container route and in CI (`hostinstall.machine_skip_reason`), PRESENT when the tool at the pinned version is already in `build/tools/bin`, INSTALLED after a checked download, FAILED with the reason otherwise; every gate runs.
- Validation of `servers:` happens at run time in a pure parser, like `toolchain:run`'s `_mounts`/`_caches` (plan ruling: the kernel has no load-time hook for one task's `with:`; building one is out of scope). Census entries only where the census test asks.
- Before every commit: the focused tests, and before the task's last commit `./simplon.sh test typecheck-python` and the full suite (serial, about 12 min). Tests never leave a module-level `os`/`subprocess` function patched until teardown: use `monkeypatch.context()`.
- No em dash. English in code. Commits with `GIT_AUTHOR_*`/`GIT_COMMITTER_*` env and the Co-Authored-By / Claude-Session trailer.

## Review Focus

1. Ctrl-C while a `prepare` (`npm ci`) runs: the prepare is ended, no server starts, rc 130 (Task 3 test).
2. A server whose children outlive it (uvicorn `--reload` spawns a reloader child; `next dev` spawns workers): SIGTERM to the process group ends them, and the port is free afterwards (Task 2 test with a real grandchild).
3. Output with partial lines or no trailing newline: nothing lost, the last partial line flushed with its prefix when the server ends (Task 2 test).
4. A server that dies at once while another is still starting: the other is terminated, the rc and last line name the dead one, no hang (Task 2 test).
5. A port held by a process this user may not signal: `ports.free` stays a no-op, the server's own bind error is shown and ends the group with its rc named (Task 3 test with a held socket of the test process itself standing in).

---

### Task 1: The `servers:` block

**Files:**
- Create: `src/simplon/tasks/devservers.py`
- Test: `src/tests/test_devservers.py`

**Interfaces:**
- Produces: `@dataclass(frozen=True) class Server: name: str; argv: tuple[str, ...]; cwd: str; port: int | None; env: Mapping[str, str]; passed: tuple[str, ...]; prepare: tuple[str, ...]` (`passed` = names passed through from the caller, per the `toolchain:run` convention); `parse_servers(raw: object, where: str) -> tuple[Server, ...]` (raises `ValueError`).

- [ ] **Step 1: Failing tests**

```python
def test_two_servers_parse_in_manifest_order(): ...          # names ("backend", "frontend"), argv tuples, cwd default ".", ports 8000/3000
def test_prepare_and_env_are_read(): ...
def test_env_pass_through_matches_toolchain_run(): ...        # the same form toolchain:run accepts
@pytest.mark.parametrize("raw, fragment", [
    ({}, "at least one server"), ([], "mapping"), ({"b": {}}, "b: `argv`"),
    ({"b": {"argv": "uv run"}}, "b: `argv`"), ({"b": {"argv": ["x"], "port": "8000"}}, "b: `port`"),
    ({"b": {"argv": ["x"], "port": 70000}}, "b: `port`"), ({"b": {"argv": ["x"], "cwd": "/abs"}}, "b: `cwd`"),
    ({"b": {"argv": ["x"], "cwd": "../out"}}, "b: `cwd`"), ({"b": {"argv": ["x"], "prepare": "npm ci"}}, "b: `prepare`"),
    ({"b": {"argv": ["x"], "colour": 1}}, "b: unknown key `colour`"),
    ({"a": {"argv": ["x"], "port": 1}, "b": {"argv": ["y"], "port": 1}}, "port 1"),   # two servers, one port
])
def test_a_malformed_block_names_server_and_key(raw, fragment): ...
```

- [ ] **Step 2: Run, expect FAIL** (`deploy/orchestrator/.venv/bin/python -m pytest src/tests/test_devservers.py -q`).
- [ ] **Step 3: Implement** `Server` and `parse_servers` as the tests pin them; each message starts with `where`.
- [ ] **Step 4: Run, expect PASS; commit** `feat(si#921): the servers block of deploy:dev-servers`.

### Task 2: Supervising the group

**Files:**
- Modify: `src/simplon/tasks/devservers.py`
- Test: `src/tests/test_devservers.py`

**Interfaces:**
- Consumes: `Server`.
- Produces: `GRACE_S = 5.0`; `@dataclass(frozen=True) class Ending: server: str | None; rc: int; why: str`; `run_group(servers: Sequence[Server], root: Path, path_prefix: Path, *, grace_s: float = GRACE_S) -> Ending` (server None when a signal ended the run).

- [ ] **Step 1: Failing tests, with real processes** (`sys.executable -c ...` as the servers; no stubs of subprocess):

```python
def test_output_is_prefixed_per_server(tmp_path, capfd): ...            # "[a] hello" and "[b] world"
def test_a_partial_last_line_is_flushed_with_its_prefix(tmp_path, capfd): ...   # Review Focus 3: print(end="")
def test_first_server_to_end_ends_the_others(tmp_path): ...              # a exits 3 at once, b sleeps 60: Ending("a", 3, ...), b's pid gone, < 10 s
def test_a_server_that_ends_with_zero_gives_rc_1(tmp_path): ...
def test_sigterm_reaches_a_grandchild(tmp_path): ...                     # Review Focus 2: server spawns a child that holds a socket; after the run the port is bindable
def test_sigint_ends_all_with_130(tmp_path): ...                         # send SIGINT to the test's own runner thread/process as run_group documents
def test_a_server_ignoring_sigterm_is_killed_after_grace(tmp_path): ...  # grace_s=0.5
def test_path_prefix_comes_first(tmp_path): ...                          # a fake `tool` in path_prefix wins over one later on PATH
```

- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.** One reader per server output (a `selectors` loop or one thread per pipe), lines prefixed as they arrive, a partial line flushed at EOF. `signal.signal` for SIGINT/SIGTERM restored on exit. Termination: `os.killpg(pgid, SIGTERM)`, wait up to `grace_s`, then `SIGKILL`; a group already gone is not an error.
- [ ] **Step 4: Run, expect PASS; commit** `feat(si#921): supervise the dev servers as one group`.

### Task 3: The task body

**Files:**
- Modify: `src/simplon/tasks/devservers.py`; `src/firn/model/simplon/catalogue/tasks.firn` (+ `./simplon.sh build model`, the regenerated catalogue and task class)
- Test: `src/tests/test_devservers.py`

**Interfaces:**
- Consumes: `parse_servers`, `run_group`, `ports.free`, `hostinstall.container_route`, `hostinstall.runs`, `Environments.is_local`, `tools.bin_dir()`.
- Produces: `PROVIDED_BY = {"uv": "uv", "node": "node", "npm": "node", "npx": "node"}`; `dev_servers(ctx: typer.Context, servers: dict | None = None) -> int` (the body); catalogue task `deploy:dev-servers` with param `servers`, help "Run the product's dev servers from the source tree on this host as one group; Ctrl-C stops them all."

- [ ] **Step 1: Failing tests**

```python
def test_container_route_refuses_naming_the_venv_route(...)
def test_a_non_local_environment_refuses_naming_it(...)
def test_a_missing_program_names_server_program_and_toolchain(...)   # argv[0] "npm" missing -> "declare `node` in `toolchains:`" and "support install"
def test_an_unknown_missing_program_names_no_toolchain(...)
def test_prepare_runs_before_any_server_in_order(...)
def test_a_failing_prepare_starts_nothing_and_names_it(...)
def test_sigint_during_prepare_starts_nothing_rc_130(...)            # Review Focus 1
def test_ports_are_freed_before_start(...)                            # ports.free called with 8000, 3000
def test_a_held_port_ends_the_group_with_the_bind_error(...)          # Review Focus 5: the test holds a socket; the server binds it and fails
def test_the_last_line_names_who_ended_the_run(...)
```

- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement**, in the order of the Global Constraints. The catalogue task follows `support_claude_plugins`'s shape in `tasks.firn`; regenerate with `./simplon.sh build model`.
- [ ] **Step 4: Run, expect PASS; typecheck; full suite; commit** `feat(si#921): deploy:dev-servers runs the product's dev servers on the host`.

### Task 4: uv as a host toolchain

**Files:**
- Create: `src/simplon/adapters/uvtool.py`
- Modify: `src/simplon/tasks/profiles.py` (`HOST_TOOLCHAINS["uv"]`)
- Test: `src/tests/test_uvtool.py`

**Interfaces:**
- Produces: `UV_VERSION = "0.13.10"`; `asset_name(system: str, machine: str) -> str | None`; `ensure(*, env: Mapping[str, str] | None = None, container: bool = False, system: str | None = None, machine: str | None = None) -> hostinstall.Outcome`.

- [ ] **Step 1: Failing tests**: asset names for the four targets and None for others; PRESENT when `build/tools/bin/uv --version` reports `0.13.10`; INSTALLED after a checked download (fake release served from a local HTTPS stand-in or a patched `fetch.download` that writes a real tarball); FAILED on a checksum mismatch leaving no binary; FAILED "could not ask" when `uv --version` hangs; SKIPPED on the container route and in CI.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement** after `oras.py`'s fetch-and-extract shape (extract only the `uv` and `uvx` binaries).
- [ ] **Step 4: Seen against the real release once:** a scratch run of `ensure` in a temp product root downloads and runs uv 0.13.10; record the output in the report.
- [ ] **Step 5: Run, expect PASS; commit** `feat(si#921): provision uv as a host toolchain`.

### Task 5: Node as a host toolchain

**Files:**
- Create: `src/simplon/adapters/nodetool.py`
- Modify: `src/simplon/tasks/profiles.py` (`HOST_TOOLCHAINS["node"]`)
- Test: `src/tests/test_nodetool.py`

**Interfaces:**
- Produces: `declared_version(data: Mapping[str, object], toolchains: tuple[str, ...], source: str) -> str | None` (None when `node` is not declared; ValueError when declared without `node: { version: }`, or when the section is present without the toolchain, or the version is not `x.y.z`); `archive_name(version: str, system: str, machine: str) -> str | None`; `ensure(version: str, *, env=None, container=False, system=None, machine=None) -> hostinstall.Outcome`.

- [ ] **Step 1: Failing tests**: the three `declared_version` refusals and the happy path; archive names for linux/darwin x64/arm64; PRESENT when `build/tools/bin/node --version` is `v<version>`; INSTALLED after a checked download that links `node`, `npm`, `npx` into `build/tools/bin`; a SHASUMS256 line missing for the archive is FAILED naming it; checksum mismatch FAILED, nothing linked; SKIPPED on container route and CI.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.** `.tar.xz` via `tarfile`; extract into a temp dir beside the target and rename, so a failed extract leaves no half tree.
- [ ] **Step 4: Seen against the real dist once** with 26.13.0 in a temp product root; record the output.
- [ ] **Step 5: Run, expect PASS; commit** `feat(si#921): provision Node as a host toolchain`.

### Task 6: Wiring, docs, census

**Files:**
- Modify: `src/simplon/tasks/hosttools.py` (gates for `uv` and `node` via `_host_gate`, the node version read once like `_extensions`); the site page that lists `support install`'s gates and the deploy group page (find them under `src/site/content/`); `with-what/rules.md` via the census test; architecture/surface inventories the suite asks for.
- Test: `src/tests/test_tasks_hosttools.py`, `src/tests/test_refusal_census.py`

- [ ] **Step 1: Failing tests**: `uv`/`node` not declared -> nothing said; declared -> one report line each; a broken `node:` section fails install naming it while every other gate runs; container route -> SKIPPED lines.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement**; let the census test name the new manifest-decided refusals (`declared_version`, the toolchain names) and add DIAGNOSIS entries; update the docs (no typed counts).
- [ ] **Step 4: typecheck, full suite, `./simplon.sh support github workflows --check`; commit** `feat(si#921): support install provisions uv and Node`.

### Task 7: Acceptance in a copy of biz-cockpit

Measurement, no code. In a scratch clone of `marcozwyssig/biz-cockpit` with the branch kernel installed editable (as si#900's acceptance did), rewrite `deploy: commands: dev:` as in spec 4.1 and add `uv`, `node` and `node: { version: "26.13.0" }`.

- [ ] **Step 1:** `support install` (scratch `HOME`/`XDG_CONFIG_HOME`): uv and Node INSTALLED; second run PRESENT.
- [ ] **Step 2:** `deploy dev` (env dev): prepare runs `npm ci` on the fresh tree; :8000 and :3000 answer; `curl localhost:3000/api/...` reaches the backend; Ctrl-C ends both, both ports free; kill one server's pid: the other ends, rc and last line name it.
- [ ] **Step 3:** Seen red: a non-local environment; a missing program (PATH without the tools and no `support install`); a malformed server entry.
- [ ] **Step 4:** Delete `dev`, `dev_backend`, `dev_frontend` from the copy's `cli.py` and show the CLI still loads and `deploy dev` still runs. Record what product Python remains around them.
