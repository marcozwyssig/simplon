"""WHICH VARIABLES CROSS THE CONTAINER BOUNDARY, and why that list needed a test (si#225).

The venv route inherits the caller's whole environment; the container route inherits exactly what
`launch.sh.j2` names and nothing else. That asymmetry is deliberate - forwarding an unbounded environment
is how a secret reaches a place nobody looked - and it means the list is a DECISION, one item at a time,
about what a product can still do once it runs in a container.

Nothing asserted that list before this file. si#206 found out the expensive way: its walk turns a
customer's refusal into a ticket through `gh`, the image carried no `gh`, and a walk on the container
route therefore asked its questions, recorded its refusals and filed none of them. si#225 put `gh` in the
image - and putting it there alone would have moved the failure rather than fixed it, because `GH_TOKEN`
is the variable `gh` reads FIRST and it was not crossing either. A walk would then have found the tool
present, skipped the sentence that says the tool is missing, and died with a 401.

BOTH FILES ARE HELD, and that is the point of reading them twice. `simplon.sh` in this repository is the
kernel's own rendered launcher and `launch.sh.j2` is what every scaffolded product gets. An edit to one
that misses the other gives simplon a capability it does not ship - which is the platform/product seam
this repository refuses everywhere else.
"""
import re

from conftest import ROOT
from simplon.cli import bootstrap
from simplon.manifest import launcherenv

#: The kernel's own launcher, and the template every scaffolded product is rendered from.
LAUNCHER = ROOT / "simplon.sh"
TEMPLATE = ROOT / "src" / "python" / "simplon" / "templates" / "launch.sh.j2"

#: A hyphenated product name, so the rendered templates also show the `<PRODUCT>_*` prefix taking `-` as `_`.
SCAFFOLDED = "foo-ctl"


def _rendered(template: str) -> str:
    """A template as `simplon init` renders it for a product: the fixed names are a placeholder in the
    template (si#479), so membership is a question about what a product receives."""
    return bootstrap._render_launcher(SCAFFOLDED, template, "deploy/orchestrator")


def _shell_texts() -> list[tuple[str, str]]:
    return [(LAUNCHER.name, LAUNCHER.read_text(encoding="utf-8")), (TEMPLATE.name, _rendered(TEMPLATE.name))]

#: The `case` arm that decides what is forwarded. Read as a pattern rather than as a literal line so a
#: reordering of the list is not a failure - the question is membership, not spelling.
_ARM = re.compile(r"^\s*(DELIVERY_\*\|[A-Z_|]+)\)\s*DOCKER_RUN\+=\(-e ", re.M)


def _forwarded(text: str) -> set[str]:
    """The names the launcher's own `case` arm forwards, as a set."""
    match = _ARM.search(text)
    assert match, "the launcher no longer has a case arm forwarding named variables"
    return set(match.group(1).split("|"))


def test_gh_token_crosses_because_gh_reads_it_before_github_token():
    """si#225. GITHUB_TOKEN was already on the list and is only `gh`'s FALLBACK; GH_TOKEN is what it reads
    first and what si#206's own broken-tracker proof was driven with."""
    # arrange / act
    forwarded = _forwarded(LAUNCHER.read_text(encoding="utf-8"))

    # assert
    assert "GH_TOKEN" in forwarded, sorted(forwarded)
    assert "GITHUB_TOKEN" in forwarded, sorted(forwarded)


def test_the_template_forwards_exactly_what_the_kernels_own_launcher_does():
    """A capability simplon keeps for itself and does not render into a scaffolded product is the seam
    this repository refuses everywhere else, and an edit to one file is how it would happen."""
    # arrange / act
    mine = _forwarded(LAUNCHER.read_text(encoding="utf-8"))
    scaffolded = _forwarded(_rendered(TEMPLATE.name))

    # assert
    assert mine == scaffolded, f"only in simplon.sh: {sorted(mine - scaffolded)}, " \
                               f"only in the template: {sorted(scaffolded - mine)}"


def test_the_prose_above_the_arm_names_the_same_variables_the_arm_forwards():
    """The comment over that `case` lists the variables in prose, and si#225 found it one name short of
    the code beneath it. A list written twice drifts; this is the cheap half of keeping it honest."""
    for name, text in _shell_texts():
        # act: the prose spells them slash-separated, the arm pipe-separated
        prose = {name for name in re.findall(r"[A-Z][A-Z_]+", text.split("WHICH VARIABLES CROSS")[1]
                                             .split("ENV_PREFIX=")[0])}

        # assert
        for forwarded in _forwarded(text) - {"DELIVERY_*"}:
            assert forwarded in prose, f"{name}: the arm forwards {forwarded} and the prose above does " \
                                       f"not name it"


def test_the_launch_parameters_a_refusal_names_reach_the_kernel_on_both_routes():
    """si#344. The cut's refusal names the migration's two commands, written in terms of where THIS
    checkout keeps its orchestrator and which image it pins; the kernel fills them from `LAUNCH_ORCH_DIR`
    and `LAUNCH_IMAGE_PIN`, so both have to be in its environment - exported on the venv route, and passed
    in the container's own coordinates on the container route."""
    for path in (LAUNCHER, TEMPLATE):
        # arrange
        text = path.read_text(encoding="utf-8")

        # act: the export, and the `-e` pairs the container run is given
        exported = {name for line in re.findall(r"^export ([A-Z_ ]+)$", text, re.M) for name in line.split()}
        crossing = dict(re.findall(r'-e "(LAUNCH_[A-Z_]+)=([^"]+)"', text))

        # assert
        assert {"LAUNCH_ORCH_DIR", "LAUNCH_IMAGE_PIN"} <= exported, f"{path.name}: {sorted(exported)}"
        assert crossing.get("LAUNCH_ORCH_DIR") == "$ORCH_IN_SRC", f"{path.name}: {crossing}"
        assert crossing.get("LAUNCH_IMAGE_PIN") == "$PIN_IN_SRC", f"{path.name}: {crossing}"
        assert 'PIN_IN_SRC="/src/${LAUNCH_IMAGE_PIN#"$ROOT/"}"' in text, path.name


# --- THE BATCH LAUNCHER (si#479) ------------------------------------------------------------------------
#
# si#225 put GH_TOKEN on the `.sh` arm only, and everything above read `.sh` files only, so nothing saw the
# `.cmd` launcher stop one name short. These hold the batch launcher's three ways in - the two namespaces
# and the fixed names - against the shell launcher's `case`, on the kernel's own `simplon.cmd` and on the
# template every scaffolded product gets.

BATCH_LAUNCHER = ROOT / "simplon.cmd"
BATCH_TEMPLATE = ROOT / "src" / "python" / "simplon" / "templates" / "launch.cmd.j2"

#: `for %%N in (CI NO_COLOR ...) do call :forward %%N` - the fixed names. Letters only inside the
#: parentheses, so the `(%LAUNCH_ENV_PASS%)` loop beside it is not read as one.
_BATCH_FIXED = re.compile(r"^for %%N in \(([A-Z_ ]+)\) do call :forward %%N$", re.M)

#: `` for /f ... (`set DELIVERY_ 2^>nul`) do call :forward %%N `` - a namespace, matched by prefix.
_BATCH_NAMESPACE = re.compile(r"\(`set ([A-Z_]+?)_ 2\^>nul`\) do call :forward %%N$", re.M)

#: `if /i "%~1"=="NAME" goto :eof` inside `:forward` - a name it refuses to forward.
_BATCH_SKIP = re.compile(r'^if /i "%~1"=="([A-Z_]+)" goto :eof$', re.M)

#: The shell arm that skips the names the launcher sets itself.
_SKIP_ARM = re.compile(r"^\s*([A-Z_|]+)\)\s*;;$", re.M)


def _batch_texts() -> list[tuple[str, str]]:
    return [(BATCH_LAUNCHER.name, BATCH_LAUNCHER.read_text(encoding="utf-8")),
            (BATCH_TEMPLATE.name, _rendered(BATCH_TEMPLATE.name))]


def test_the_batch_launcher_forwards_the_same_fixed_names_as_the_shell_one():
    """si#479. The `.cmd` loop forwarded CI, NO_COLOR, TERM, TZ and GITHUB_TOKEN - GH_TOKEN, the one `gh`
    reads first, stopped at the boundary on Windows only."""
    # arrange
    shell = _forwarded(LAUNCHER.read_text(encoding="utf-8")) - {"DELIVERY_*"}
    for name, text in _batch_texts():
        # act
        loops = _BATCH_FIXED.findall(text)
        assert len(loops) == 1, f"{name}: expected one fixed-name forwarding loop, found {loops}"
        batch = set(loops[0].split())

        # assert
        assert batch == shell, f"{name}: only in the .cmd: {sorted(batch - shell)}, " \
                               f"only in the .sh: {sorted(shell - batch)}"


def test_the_batch_launcher_forwards_the_kernels_namespace_and_the_products():
    """The `.sh` arm's other two ways in: `DELIVERY_*` and `"$ENV_PREFIX"_*`, the prefix being the
    product name upper-cased with `-` as `_`. simplon's own `simplon.cmd` must say SIMPLON."""
    for name, text in _batch_texts():
        # act
        namespaces = _BATCH_NAMESPACE.findall(text)

        # assert
        assert "DELIVERY" in namespaces, f"{name}: {namespaces}"
        expected = "SIMPLON" if name == "simplon.cmd" else "FOO_CTL"
        assert expected in namespaces, f"{name}: {namespaces}"
        assert len(namespaces) == 2, f"{name}: {namespaces}"


def test_the_batch_launcher_skips_the_names_the_shell_one_skips():
    """The names the launcher sets on the container line itself; a host value of them must not cross."""
    # arrange
    arm = _SKIP_ARM.search(LAUNCHER.read_text(encoding="utf-8"))
    assert arm, "the shell launcher no longer has a skip arm"
    shell = set(arm.group(1).split("|"))
    for name, text in _batch_texts():
        # act
        batch = set(_BATCH_SKIP.findall(text.split("\n:forward\n")[1].split("goto :eof\n\n")[0] + "\n"))

        # assert
        assert batch == shell, f"{name}: only in the .cmd: {sorted(batch - shell)}, " \
                               f"only in the .sh: {sorted(shell - batch)}"


def test_both_launchers_forward_the_one_list_the_kernel_keeps():
    """si#479's repair: the fixed names are written once, `launcherenv.FORWARDED`, and rendered into both
    templates - so neither template may carry a literal list of its own beside the placeholder."""
    # arrange
    expected = set(launcherenv.FORWARDED)
    for name, text in _shell_texts():
        # act / assert
        assert _forwarded(text) - {"DELIVERY_*"} == expected, name
    for name, text in _batch_texts():
        assert set(_BATCH_FIXED.findall(text)[0].split()) == expected, name
    assert "{{ forwarded_sh }}" in TEMPLATE.read_text(encoding="utf-8")
    assert "{{ forwarded }}" in BATCH_TEMPLATE.read_text(encoding="utf-8")


# --- WHAT A WORKFLOW'S RUNNER SETS (si#1156) -------------------------------------------------------------
#
# A derived workflow runs the launcher on a runner, and the runner sets GitHub's own `GITHUB_*` and
# `RUNNER_*`. On the venv route the kernel inherits all of them; on the container route only the fixed list
# crossed, so `release:tag`'s branch check read an unset `GITHUB_REF` as "not started from Actions" and
# skipped, and `secrets.register` never wrote `::add-mask::` (it asks `GITHUB_ACTIONS`). netctl found
# `GITHUB_ACTOR` missing. Measured against a recording docker with the real rendered launcher.

#: A token step's minted App token: distinctive, so its absence from every docker line means something.
_APP_TOKEN = "fake-app-token-value-1156"

#: What a runner sets, plus what a workflow's `env:` and the kernel's own steps add. Values are stand-ins.
_RUNNER = {
    "CI": "true", "GITHUB_ACTIONS": "true", "GITHUB_ACTOR": "someone", "GITHUB_API_URL": "https://api.example",
    "GITHUB_REF": "refs/heads/main", "GITHUB_REPOSITORY": "owner/repo", "GITHUB_RUN_ID": "7",
    "GITHUB_SERVER_URL": "https://example", "GITHUB_SHA": "deadbeef",
    "GITHUB_STEP_SUMMARY": "/runner/_temp/summary", "GITHUB_PATH": "/runner/_temp/path",
    "GITHUB_ENV": "/runner/_temp/env", "GITHUB_OUTPUT": "/runner/_temp/out",
    "GITHUB_EVENT_PATH": "/runner/_temp/event.json", "GITHUB_WORKSPACE": "/runner/work",
    "RUNNER_TEMP": "/runner/_temp", "RUNNER_TOOL_CACHE": "",
    "ACTIONS_RUNTIME_TOKEN": "s1", "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "s2", "GH_APP_TOKEN": _APP_TOKEN,
    "DOCKER_REGISTRY": "ghcr.io", "DOCKER_NAMESPACE": "owner", "DEMOCTL_DOCKER_REGISTRY": "ghcr.io",
}


def _crossed(line: str) -> set[str]:
    """The names a recorded `docker run` line hands the kernel's container, with or without a value."""
    return {name for name in re.findall(r"(?:^| )-e ([A-Za-z_][A-Za-z0-9_]*)(?==| |$)", line)}


def test_the_runner_names_the_kernel_reads_cross_and_nothing_secret_or_unasked_does(tmp_path):
    """si#1156, si#1170. The plain `GITHUB_*` names a kernel task reads reach it on the container route as they
    do on the venv route. A runner's own tokens and a workflow `env:` name outside the product's namespace do
    not; nor does a runner path, which names a file outside the mounted tree. A token step's `GH_APP_TOKEN`
    crosses only because the scaffold's `release:tag` derives it (si#1170 decision 8), and only by name: its
    value is on no docker line. `test_the_app_token_does_not_cross_for_a_product_without_release_tag` holds
    the other half, and the tag command alone keeping it is `test_release_tag_env_derived`'s."""
    from test_launch_container import _product, _run

    # arrange: the scaffold binds `release:tag`
    root = _product(tmp_path)
    assert "release:tag" in (root / "democtl.yaml").read_text(encoding="utf-8")

    # act
    done = _run(root, "help", env=_RUNNER)

    # assert
    assert done.returncode == 0, done.stderr
    crossed = _crossed(done.docker[-1])
    read = {"GITHUB_ACTIONS", "GITHUB_ACTOR", "GITHUB_API_URL", "GITHUB_REF", "GITHUB_REPOSITORY",
            "GITHUB_RUN_ID", "GITHUB_SERVER_URL"}
    assert read <= crossed, sorted(read - crossed)
    assert "DEMOCTL_DOCKER_REGISTRY" in crossed
    unasked = {"ACTIONS_RUNTIME_TOKEN", "ACTIONS_ID_TOKEN_REQUEST_TOKEN", "DOCKER_REGISTRY",
               "DOCKER_NAMESPACE", "GITHUB_SHA", "GITHUB_STEP_SUMMARY", "GITHUB_PATH", "GITHUB_ENV",
               "GITHUB_OUTPUT", "GITHUB_EVENT_PATH", "GITHUB_WORKSPACE", "RUNNER_TEMP"}
    assert not unasked & crossed, sorted(unasked & crossed)
    # si#1170: by name where `release:tag` derives it, never by value
    assert "GH_APP_TOKEN" in crossed
    assert "-e GH_APP_TOKEN=" not in done.docker[-1]
    assert not [line for line in done.docker if _APP_TOKEN in line]


def test_the_app_token_does_not_cross_for_a_product_without_release_tag(tmp_path):
    """si#1156, si#1170. Without a `release:tag` command nothing derives `GH_APP_TOKEN`, so a launcher rendered
    for that manifest does not forward it, whatever the runner set."""
    import yaml

    from simplon.cli import bootstrap
    from test_launch_container import _product, _run

    # arrange: the scaffold with its tag command taken out, and the launchers rendered for that manifest
    root = _product(tmp_path)
    path = root / "democtl.yaml"
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    commands = document["ci"]["release"]["commands"]
    tags = [name for name, spec in commands.items() if isinstance(spec, dict) and spec.get("task") == "release:tag"]
    assert tags, "the scaffold binds no release:tag - this test has lost its subject"
    for name in tags:
        del commands[name]
    path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    assert bootstrap.main(["init", "democtl", "--dir", str(root), "--launchers-only"]) == 0

    # act
    done = _run(root, "help", env=_RUNNER)

    # assert
    assert done.returncode == 0, done.stderr
    assert "GH_APP_TOKEN" not in _crossed(done.docker[-1])
    assert not [line for line in done.docker if _APP_TOKEN in line]


def _runner_names_read() -> set[str]:
    """Every `GITHUB_*` / `RUNNER_*` string constant in the kernel's own code - the names it may read off a
    runner. Read off the AST, so a docstring or comment that mentions one is not a read.

    THE LIMIT: only a whole constant counts. A name built at run time (`f"GITHUB_{x}"`, `"GITHUB_" + x`) or
    read through `os.environ` iteration is not seen, so such a read escapes this census. None exists today;
    write the name out whole and it is held."""
    import ast
    found: set[str] = set()
    for path in (ROOT / "src" / "python" / "simplon").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                    and re.fullmatch(r"(GITHUB|RUNNER)_[A-Z0-9_]+", node.value):
                found.add(node.value)
    return found


def test_every_runner_name_the_kernel_reads_is_forwarded_or_held_back_with_its_reason():
    """si#1156. A new `os.environ.get("GITHUB_X")` in a task must be decided, not discovered: either the
    launchers forward it (`launcherenv.FORWARDED_ROLES`, with its role) or `launcherenv.HELD_BACK` says why
    it stays on the host. Neither, and it would be read unset on the container route only."""
    # arrange
    decided = set(launcherenv.FORWARDED_ROLES) | set(launcherenv.HELD_BACK)

    # act
    read = _runner_names_read()

    # assert
    assert read - decided == set(), f"read by the kernel, neither forwarded nor held back: {sorted(read - decided)}"
    assert not set(launcherenv.FORWARDED_ROLES) & set(launcherenv.HELD_BACK)
    assert all(reason.strip() for reason in launcherenv.HELD_BACK.values())
