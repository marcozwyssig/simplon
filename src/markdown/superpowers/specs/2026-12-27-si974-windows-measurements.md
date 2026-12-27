# What only a real Windows machine can show about the `.cmd` launcher (si#974)

Written 2026-12-27. The template is changed: each of the three calls of the kernel ends its line with `& exit /b`, so
cmd.exe has nothing left to read when `support launchers` has rewritten the file. Tests on Linux hold the text. How cmd.exe
behaves is read from its documentation and not measured.

A Windows machine at GitHub answers everything but the last group. Use a scratch product with the launchers of this
version, and one with those of 0.94.0 to see the old behaviour.

## The changed lines

| # | Do | Expected |
|---|---|---|
| 1 | with the 0.94.0 launcher, add a long comment near its top, then `<product>.cmd support launchers` | an odd message or a wrong exit code: the hazard is real. If not, say so in the ticket; the change costs nothing |
| 2 | the same with the new launcher | the command's own output and nothing after it |
| 3 | `<product>.cmd <a command that fails with 3>`, then `echo %ERRORLEVEL%`; the same from PowerShell with `$LASTEXITCODE`, and with `cmd /c` | 3 each time: `exit /b` without a number keeps it |
| 4 | the same with a command that is green | 0 |
| 5 | set `DELIVERY_ROUTE=venv` and run any command | the line for the route `inside` does not run, its `& exit /b` neither |
| 6 | an argument with `&` or `)` in quotes | arrives as written |

## What is new beside them

| # | Do | Expected |
|---|---|---|
| 7 | delete `.venv`, run without `DELIVERY_NEXUS_URL` | installs, no message about a server |
| 8 | the same with `DELIVERY_NEXUS_URL=https://127.0.0.1:9` | one line that names the address and the reason, then the install |
| 9 | a requirement that does not exist | red with pip's own message, and no `.deps-stamp` |
| 10 | `layout: python_roots:` with one directory, `support launchers`, a command that imports from it | the import works |

## The venv check (si#847, merged into this ticket)

| # | Do | Expected |
|---|---|---|
| 11 | a venv whose base Python was uninstalled, and one whose base Python was moved | the check answers 3 with a sentence, one rebuild, the command runs |
| 12 | a venv python that never answers | after 120 s "no verdict", and the run ends. If it hangs, the redirector's child holds the pipes |
| 13 | the checkout reached under another case, by its 8.3 name and through a junction | no rebuild |
| 14 | Ctrl-C during the check, and a host Python that crashes | the exit code cmd.exe sees. A negative one counts as "whole" today, because `if errorlevel` compares signed |
| 15 | the checkout below `C:\Program Files (x86)` | the messages inside `if (...)` blocks are printed whole |

## Only on a person's own Windows

- The Python of the Microsoft Store, as the host's Python and as the venv's base.
- Ctrl-C at a console during a command on the container route, with Docker Desktop.
