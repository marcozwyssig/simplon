---
title: "Running a command"
weight: 6
---

What you see while a command runs, where its output is kept, and how to ask for the plain version.

## Attached to a terminal, you get the plan as a tree

A command that runs several steps draws them. The plan is on the left, one row per step with its state
icon and its duration; the highlighted step's live output is on the right.

```text
 simplon build all                                    01:12

 ✓ build                             ┌ package ──────────────┐
   ✓ wheel                <0.1s      │ running setup.py       │
   ⠹ package               1.2s      │ creating build/lib     │
   · docs                            │ copying src/simplon    │
 · test                              │                        │

 q Quit  ↑↓ Move  f Follow  n Next failure  / Filter  c Copy  s Save
```

An aggregate row is never run itself: its state is derived from the children below it. The exit code
comes from the steps, never from what the screen shows.

| key | what it does |
|---|---|
| `q` | quit - the run stops and the record is still written |
| `↑` `↓` | move the cursor between rows |
| `f` | follow: the cursor jumps to whatever is running |
| `n` | jump to the next failure |
| `/` | filter the rows by a substring; `/` again closes it |
| `c` | copy the highlighted step's output |
| `s` | save the highlighted step's output to a file |
| drag, then `ctrl+c` | copy just the part of the output pane you marked with the mouse |

Copying goes to the desktop clipboard through `wl-copy` on Wayland, or `xclip` or `xsel` on X11, and
the notice says which tool took it. If the tool fails, the notice says why and does not claim a copy.
With no desktop session, as over SSH, the text goes to the terminal as OSC 52. Whether it arrived
cannot be seen from inside the app, so the notice says that. VTE terminals such as Tilix and GNOME
Terminal drop it, and then `s` is the way out (si#516).

## A single command with phases shows them too

A command that is no plan writes to the terminal, and most should: they are short, or what they print is
the answer. Two commands of the catalogue run for minutes through phases that depend on each other, and at
a terminal they draw them the same way (si#1335):

```text
 deploy:carrier                                       02:41

 ↻ deploy:carrier                    ┌ docker ───────────────┐
   ✓ storage               0.4s      │ TASK [Docker is there] │
   ✓ machine              1m 32s     │ ok: [hausportainer]    │
   ✓ address               0.2s      │                        │
   ↻ docker               1m 08s     │                        │
```

- **A red phase stops the command.** It is named with its last lines and the path of its whole log,
  `build/logs/<task>-<phase>.log`, and the exit code is the command's own.
- **`q` lets the running phase finish** and starts no other: it may be between a request and its answer. Its
  further output goes to the terminal, and the exit code is 1 when a phase was not started.
- **In a plan the command is one row** and draws nothing of its own.
- **Without a terminal nothing changes**: the output is what the command always printed, with no tree and no
  log per phase. The same holds when only stdin is redirected, because `q` could not be typed.
- **`deploy:carrier` still shows a new API token once.** It appears on the terminal after the UI has closed,
  and in no log.

### Which tasks draw their phases

| task | drawn | phases, or why not |
|---|---|---|
| `deploy:carrier` | yes | storage, machine, address, docker; a carrier that is only a machine ends after the second |
| `deploy:up` on `portainer` | yes | directories (when the environment declares some), registry, stack |
| `deploy:up` on `docker` | yes | image, container, health |
| `deploy:up` on `devcontainer`, or of a `client` | no | one phase: the devcontainer CLI, or the download |
| `deploy:up` on `dev-servers`, `deploy:dev-servers` | no | runs until Ctrl-C, and the servers' output is what you came for |
| `deploy:up` on a product's own backend | the product decides | its `deploy` may call `run_phases` itself, below |
| `deploy:compose` | no | one `docker compose up --wait`, with a diagnosis after it |
| `test:walk` | its own way | a person answers in it |
| `test:generated`, `test:accept` | no | they go on after a red entry, and phases stop at the first |
| `test:choco`, `test:host-msi` | no | what they installed is removed after a red check too |
| `support:install`, `vcs:auth-scopes` | no | they may ask at the terminal (sudo, Homebrew, `gh`) |
| `runner:privileges`, `runner:disk-hygiene`, `runner:arm64` | no | run once per host, and what they changed is the answer |
| `support:sources`, `support:nexus`, `support:toolchain` | no | a few lines each, and those are the answer |
| `release:check` | no | many quick questions, and the list of answers is the result |
| the other `build:`, `docs:`, `test:` and `release:` tasks | no | one tool or one upload, with short checks around it |

### Phases in a product's own command

A body names its phases and hands them over; the kernel draws them, or calls them one after another where
nothing is drawn:

```python
from simplon.kernel.steps import Phase, run_phases

def bring_up() -> int:
    address = ""

    def machine() -> int:
        nonlocal address
        address = create_machine()
        return 0

    def software() -> int:
        return install_on(address)

    return run_phases("lab:up", [Phase("machine", machine), Phase("software", software, "Docker and the agent")])
```

A phase returns an exit code, or nothing for 0. The first that returns another one ends the command with it;
one that raises ends it with that exception. The first argument is the heading and names the logs. **Ask before
the phases start**: while they are drawn the UI holds the keys, and a tool that asks gets an end of file. Start
tools through `simplon.kernel.run`; a child started past it writes across the screen.

## The output outlives the screen

The UI is gone the moment the run ends, so nothing you need is kept only there.

- **Each step writes its own log** to `build/logs/<step>.log` - which is the only way to read a long
  step's output back after the UI is gone.
- **The whole run writes a transcript** to `build/logs/run-transcript.log`, on *both* the terminal and
  the plain path, because the run most worth attaching to a ticket is a red one from CI.
- **A failure report is printed after the UI exits**, onto the terminal you are left looking at. A run
  with no failure prints nothing there, so a green run is not one line longer.

## Without a terminal, you get a flat log

Piped, redirected or in CI, the same plan runs as a flat log - one line per step, the tree printed once
at the end in the same icons - so a log stays a log. The verdict is identical either way.

**You can ask for that on purpose**, rather than arranging for a redirection:

```text
$ ./myctl.sh --no-tui build all
```

The flag sets `SIMPLON_NO_TUI=1`, and a workflow can export that variable directly instead:

```yaml
env:
  SIMPLON_NO_TUI: "1"
```

The variable is the one that travels. A plan's steps are separate `./myctl.sh <step>` processes, so a
flag on the parent reaches none of them while the variable reaches all of them. A value that is neither
`0` nor `1` leaves the runner where it was and says so.

`./myctl.sh --help` names both forms in the lines below the command panels (si#517). The flag is read
only before the first command word, so a group's `--help` does not repeat it.

{{< callout type="info" >}}
Redirection still works exactly as it did. `--no-tui` is a second way to say it, not a replacement.
{{< /callout >}}

## When the UI cannot start

Two cases, and they are no longer the same case.

**Textual is not installed.** The plain runner takes over without comment. That is a supported way to run
this - the headless path does not require Textual at all.

**Textual is installed and broken** - a half-finished install, a version that does not fit, anything that
falls over while the UI is being built. That now **fails, and says what happened**.

{{< callout type="warning" >}}
Until 0.13.0 the second case looked exactly like the first: a broken install quietly produced a
plain-looking run with a normal exit code, indistinguishable from a deliberate redirection. If a machine
has been giving you plain output for a reason nobody checked, it will now tell you instead.
{{< /callout >}}

## The first run after setup installs the Claude Code plugins

When the launcher has just installed its dependencies, and the product has the `claude` toolchain, the
kernel installs the missing Claude Code plugins before the command runs (si#525). It prints one line:
skipped and why, nothing missing, installed N and a reminder to restart Claude Code, or failed and
which plugin. It never fails the command. The container route skips it, because `claude` runs on the
host.

## Two neighbouring questions

**How many steps run at once** is the machine's answer rather than the manifest's - `SIMPLON_MAX_PARALLEL`,
default four or the CPU count, whichever is smaller. Which steps *may* run together is declared, and that
is [`parallel:` in the manifest](../manifest/#parallel-the-one-key-that-suspends-list-order).

**What the kernel itself runs in** - Python in a virtual environment on this host, or a container - is
`DELIVERY_ROUTE`, and it is [two routes, one CLI](../what-init-wrote/#two-routes-one-cli).
