# si#921: a product's dev servers, run by the kernel on the host

Status: design, decided by Marco on 2026-11-28 (choice lists in the session that wrote this file). Milestone
M1, lane L4. Reported by biz-cockpit (si#921, refs si#895, biz-cockpit#389, si#672).

## 1. Intent

The owner of biz-cockpit wants no product-specific Python left in biz-cockpit (si#895). What remains in
`orchestrator/cli.py` for running the product locally is `dev`, `dev_backend`, `dev_frontend`: the kernel's
`ports.free`, a `bash -c "trap 'kill 0' INT TERM; a & b & wait"`, and `uv run ... uvicorn --reload` /
`npm run dev` on the host. That belongs in the kernel, described by the manifest.

Marco's three stages (2026-11-28), which set the frame:

- **local:** the dev servers run straight from the source tree on the host, no docker;
- **test** and **prod:** the images from GHCR (prod on Portainer).

So the ticket's premise (dev servers in the tool image, ports published, data mounted from outside the tree)
is withdrawn: on the host there is nothing to publish and the data stays where it is (`~/.biz-cockpit`).

## 2. Goals, non-goals, anti-goals

Goals:

- A catalogue task, `deploy:dev-servers` (Marco 2026-11-28: approach A, a task named for what it does),
  that runs the servers a manifest lists as one group on the host.
- The kernel provisions the tools the servers run on, uv and Node (Marco 2026-11-28), so a host without them
  (the Proxmox LXC biz-cockpit runs on) can start the servers after `support install`.
- biz-cockpit can delete `dev`, `dev_backend`, `dev_frontend` and its use of `ports.free`.

Non-goals:

- Dev servers in a container; publishing ports; a docker network; mounts outside the tree (withdrawn, 1).
- A general "run several host commands as a group" task (approach B, rejected 5).
- System libraries a server needs from the host (WeasyPrint's glib/pango on macOS via Homebrew): the kernel
  cannot provision them. A product states the library path in the server's `env:` (biz-cockpit's
  `_apply_host_library_path` becomes manifest data).

Anti-goals (a failure even if it works):

- A group that stays half up: one server dead and the other still serving, with the run looking alive.
- A Ctrl-C that leaves a server running (an orphan holding the port is the accident `ports.free` exists for).
- A server that starts against the wrong data: the task serves the local data, so it refuses an environment
  that is not local (4.4).
- A missing tool reported as a crash or a hang, or a tool installed as a side effect nobody chose without
  saying so.

## 3. Constraints

- `ports.free` stays a courtesy, never a gate (its module docstring): a port it cannot free is learned from
  the server's own bind error.
- Host tools are provisioned by `support install` deliberately and up front (`hosttools` docstring); every
  gate reports in its own words and every gate runs even after one fails; on the container route and in CI
  the host gates are SKIPPED (si#710).
- Pinned versions with checksums; downloads into the host tool directory (`tools_bin()`, `build/tools/bin`).
- Measured population (2026-11-28, all nine reachable manifests): only biz-cockpit runs dev servers.

## 4. The design

### 4.1 The manifest

The command lives where biz-cockpit has it today (`deploy dev`, env-first group), its task the new
coordinate:

```yaml
deploy:
  commands:
    dev:
      task: deploy:dev-servers
      with:
        servers:
          backend:
            argv: [uv, run, --project, src/backend, uvicorn, --factory, app.main:create_app,
                   --reload, --reload-dir, src/backend/src, --port, "8000"]
            port: 8000
            env: { DYLD_FALLBACK_LIBRARY_PATH: /opt/homebrew/lib }
          frontend:
            prepare: [sh, -c, "[ node_modules/.package-lock.json -nt package-lock.json ] || exec npm ci"]
            argv: [npm, run, dev]
            cwd: src/frontend
            port: 3000
```

Per server: `argv` (required, a list of strings), `cwd` (a relative path under the root, default the root),
`port` (optional integer), `env` (optional), `prepare` (optional, a list of strings).

- `env:` works exactly as `toolchain:run`'s (Marco 2026-11-28): fixed strings, and `env: { pass: [NAME] }`
  passes the caller's value through (launcherenv, si#492). No expansion, no per-OS values. biz-cockpit writes the whole library path,
  dyld's default included; Linux ignores `DYLD_*`. Cost accepted: an Intel Mac (`/usr/local`) needs another
  value. Reopens when somebody develops on one.
- `prepare:` (Marco 2026-11-28) runs in the server's `cwd` with its `env`, before any server starts, one
  server after the other in manifest order. A non-zero rc stops the run before anything starts, naming the
  server and the rc. Its condition (here: only when the lockfile is newer than `node_modules`) is the
  product's, written in the argv, as biz-cockpit's gates already do. Same idea as si#672's prepare-if-stale
  for `toolchain:run`; not unified here. Server names are the map keys and prefix the
output. Malformed entries are diagnoses naming the server and the key. They are refused when the command
runs, not when the manifest loads, so `help` does not see them (ruling, SDD pre-flight 2026-11-28: the kernel
has no load-time hook for one task's `with:`, building one was out of scope; the parser is pure, as
`toolchain:run`'s `_mounts` is).
- Migration: the product replaces its `dev` command with the block above AND deletes its old `tasks: dev:`
  entry. Left in place, the kernel refuses a task that bears a command's name, and that refusal is decided at
  load time, so every command, `help` included, is refused (measured in the biz-cockpit acceptance copy,
  Task 7, 2026-11-28).

### 4.2 Running the group

- Before starting: for every server, the program `argv[0]` (and `prepare[0]`) must run (presence is not
  capability). Only the programs a kernel toolchain provides (`uv`, `node`, `npm`, `npx`) are probed with
  `--version`; any other bare program is resolved on the servers' PATH only, and a relative path must be an
  executable file (ruling, Task 3 review 2026-11-28: a non-zero `--version` does not mean "does not run" for
  an arbitrary program, `sh --version` is rc 2 on dash and `go` has no such flag; cost: a broken unknown
  program is found only when it starts). A program the system then cannot start (a missing `#!`
  interpreter, a file that is neither a binary nor a script) is refused naming the server and the program,
  not a traceback (final review 2026-11-28). A missing one is refused naming the server and the program; when the
  kernel knows a toolchain that provides it (`uv` from `uv`; `node`, `npm`, `npx` from `node`), the message
  says to declare that toolchain in `toolchains:` if it is not, and to run `support install` (my call: a
  run-time message, no load-time rule tying `argv[0]` to a toolchain). On the container route the task
  refuses: host processes cannot start from inside the kernel's container; the message names the venv route.
- uv keeps its own mechanism: `uv run` syncs the project's `.venv` and, when the project's Python is not on
  the host, downloads a managed CPython into uv's own directory. That is uv, chosen as the tool, and the
  documentation says so; the kernel does not switch it off. Then
  `ports.free(port)` for every declared port.
- Each server starts as its own process group (new session) with the manifest's `env` over the caller's
  environment and `build/tools/bin` put first on PATH after that, so a manifest PATH cannot drop the
  provisioned tools (ruling, final review 2026-11-28; cost: a product cannot put its own PATH first). Its
  output is line-prefixed with its name. Its stdin is `/dev/null` (ruling, Task 2 2026-11-28: the servers run
  unattended as a group and two servers cannot share one keyboard; cost: `next dev`'s key shortcuts are gone).
- The run ends when the first server ends or on Ctrl-C, SIGTERM or SIGHUP: every server's group gets TERM,
  then KILL after a grace period; the task waits for all of them. SIGHUP is handled like the other two
  (ruling, Task 2 2026-11-28: the servers sit in their own sessions, so a closed terminal hangs up only the
  task, and the servers would be orphaned holding their ports). Exit code: a server that exits gives its rc,
  and 1 when it exited with rc 0 (a dev server that stops by itself is not success); a signal gives 128+n:
  130 for Ctrl-C, 143 for SIGTERM, 129 for SIGHUP. The last line names which server ended the run and how.

### 4.3 uv and Node

Two new host toolchains, declared in `toolchains:` like `brew` and `gh`: `uv` and `node`.

- `support install` gains a gate for each declared one: present at the pinned version, nothing to do;
  otherwise download the pinned release with its checksum into `build/tools/bin` (Node: its `bin/` tree).
  SKIPPED on the container route and in CI, as every host gate.
- uv's version is the kernel's pin (as oras's is). Node's version is the product's: `node: { version: ... }`
  in the manifest (biz-cockpit: the version of its gate image, 26.13.0), because a frontend's lockfile is
  tied to a Node major. `node` declared without `node: { version: }` is a diagnosis (the gate reads it).
- `deploy:dev-servers` puts `build/tools/bin` first on the servers' PATH, so a provisioned tool wins over an
  older one on the host.

### 4.4 Only a local environment (my call)

The servers serve the local tree and the local data. The task refuses when the active environment's backend
is not `local`, naming the environment and the command for the local one (biz-cockpit's
`_require_local_env`, which exists because cockpit acts on real books). A diagnosis, not an expression rule:
what it refuses would have served the wrong data.

## 5. Approaches considered

- **A. A task named for dev servers** (picked, Marco 2026-11-28). The name says what it is for, ports belong
  to the concept, one consumer.
- B. A general "host command group" task. Rejected: same mechanics, no second consumer, and a general group
  invites gates that belong in an image. Reopens when a second product needs to group something that is not
  a dev server.
- Dev servers in the tool image (the ticket's premise). Rejected by Marco's three stages (1).
- Dev servers in the image only on hosts without uv/npm. Rejected: the kernel provisions uv and Node instead
  (Marco 2026-11-28).

## 6. Left to the builder

- The exact uv pin and its download source and checksum form; Node's distribution and checksum file per
  OS/arch; what "present at the version" probes.
- Grace period and how the prefixing handles partial lines.
- Census entries and `with-what/rules.md` for every new refusal.
- Whether `ports.free` runs per server just before that server starts or all before any starts.

## 7. Acceptance

- In a copy of biz-cockpit with its `dev` command rewritten as in 4.1: `deploy dev` on a host with uv and
  Node starts both servers; the backend answers on :8000, the frontend on :3000 and its `/api` rewrite
  reaches the backend; Ctrl-C ends both and frees both ports; killing one server ends the other and the rc
  and last line name it.
- On a host without uv and Node: `deploy dev` refuses naming the program, the toolchain to declare and
  `support install`; after `support install` (with `uv` and `node` declared) it prepares (`npm ci` on a
  fresh tree) and starts.
- Seen red first: a malformed server entry; a non-local environment; a missing program.
- biz-cockpit's `dev`, `dev_backend`, `dev_frontend` can be deleted (measured by doing it in the copy).
