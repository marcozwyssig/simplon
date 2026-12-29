"""Unit tests for simplon.tasks.hosttools - `support install`, the command that provisions the host
tooling the kernel itself cannot work without. Nothing here installs anything: every gate is
monkeypatched, so the suite proves what the command DECIDES and reports. AAA throughout.
"""
import pytest
import yaml

from simplon.manifest import context
from simplon.adapters import oras
from simplon.manifest.context import ProductContext
from simplon.tasks import hosttools


@pytest.fixture(autouse=True)
def _registered_context(monkeypatch, tmp_path):
    monkeypatch.setattr(context, "_current",
                        ProductContext("sample", tmp_path / "repo", tmp_path / "sample.yaml"))
    # si#525: `support install` now reads the manifest for the `claude` toolchain, so it has to exist
    (tmp_path / "sample.yaml").write_text("product: sample\nwords: 2\n", encoding="utf-8")


def test_it_provisions_oras(monkeypatch):
    # arrange
    provisioned = []
    monkeypatch.setattr(oras, "ensure_oras", lambda: provisioned.append(1))

    # act
    rc = hosttools.install()

    # assert
    assert provisioned == [1]
    assert rc == 0


def test_a_tool_that_could_not_be_provided_is_reported_as_a_failed_command(monkeypatch):
    # arrange: the gate exhausted package manager AND download
    def refuse():
        raise oras.OrasError("no oras and no way to get one")
    monkeypatch.setattr(oras, "ensure_oras", refuse)

    # act
    rc = hosttools.install()

    # assert: a non-zero exit, not a traceback - this is a command, not a library call
    assert rc == 1


# --- si#526: the brew and gh toolchains ---------------------------------------------------------------------

from simplon.adapters import brew, gh  # noqa: E402
from simplon.adapters.hostinstall import Outcome, State  # noqa: E402
from simplon.tasks import claudeplugins, profiles  # noqa: E402


def _declare(tmp_path, *names):
    lines = "".join(f"  - {name}\n" for name in names)
    (tmp_path / "sample.yaml").write_text(f"product: sample\nwords: 2\ntoolchains:\n{lines}" if names
                                          else "product: sample\nwords: 2\n", encoding="utf-8")


@pytest.fixture
def gates(monkeypatch):
    """Recorders in place of the real gates; each answers what the test put in `answers`."""
    order, answers = [], {}
    monkeypatch.setattr(oras, "ensure_oras", lambda: order.append("oras"))
    def fake(name):
        def ensure(**kw):
            order.append(name)
            return answers.get(name, Outcome(State.PRESENT))
        return ensure
    monkeypatch.setattr(brew, "ensure", fake("brew"))
    monkeypatch.setattr(gh, "ensure", fake("gh"))
    return order, answers


def test_undeclared_gh_and_brew_are_not_asked(gates, tmp_path, capsys):
    # arrange
    order, _ = gates
    _declare(tmp_path)

    # act
    rc = hosttools.install()

    # assert: OFF is silent, too
    assert rc == 0
    assert order == ["oras"]
    out = capsys.readouterr()
    assert "gh" not in out.out + out.err and "brew" not in out.out + out.err


def test_install_runs_brew_before_gh_so_gh_can_use_it(gates, tmp_path):
    # arrange
    order, _ = gates
    _declare(tmp_path, "gh", "brew")

    # act
    hosttools.install()

    # assert
    assert order == ["brew", "oras", "gh"]


def test_no_route_for_gh_fails_the_command(gates, tmp_path):
    # arrange
    _, answers = gates
    answers["gh"] = Outcome(State.NO_ROUTE, "no brew, winget or apt")
    _declare(tmp_path, "gh")

    # act
    rc = hosttools.install()

    # assert
    assert rc == 1


def test_skipped_brew_does_not_fail_the_command(gates, tmp_path):
    # arrange
    _, answers = gates
    answers["brew"] = Outcome(State.SKIPPED, "Homebrew does not run on Windows")
    _declare(tmp_path, "brew")

    # act
    rc = hosttools.install()

    # assert
    assert rc == 0


def test_every_gate_runs_after_one_failed(gates, tmp_path):
    # arrange
    order, answers = gates
    answers["brew"] = Outcome(State.FAILED, "install.sh exited 1")
    _declare(tmp_path, "brew", "gh")

    # act
    rc = hosttools.install()

    # assert
    assert rc == 1
    assert order == ["brew", "oras", "gh"]


def test_a_broken_toolchains_list_is_reported_and_the_other_gates_still_run(gates, tmp_path):
    # arrange
    order, _ = gates
    _declare(tmp_path, "brwe")

    # act
    rc = hosttools.install()

    # assert
    assert rc == 1
    assert order == ["oras"]


def test_brew_is_a_known_toolchain():
    # act / assert
    assert "brew" in profiles.known_toolchains()


def test_github_plugin_requires_gh():
    # act
    eff = claudeplugins.effective({"product": "x", "toolchains": ["claude"]})

    # assert
    assert eff is not None and eff.needs[f"github@{claudeplugins.BUILTIN_MARKETPLACE}"] == ("gh",)


def test_an_unreadable_manifest_is_reported_and_the_other_gates_still_run(gates, tmp_path):
    # arrange: final review - manifest_data() raises RuntimeError, not ValueError, on broken YAML
    order, _ = gates
    (tmp_path / "sample.yaml").write_text("product: sample\nwords: 2\ntoolchains: [gh\n", encoding="utf-8")

    # act
    rc = hosttools.install()

    # assert
    assert rc == 1
    assert order == ["oras"]


# --- si#630: the gh extensions a product declares ---------------------------------------------------------

from simplon.adapters import hostinstall  # noqa: E402


def _declare_extensions(tmp_path, toolchains, extensions):
    (tmp_path / "sample.yaml").write_text(yaml.safe_dump(
        {"product": "sample", "words": 2, "toolchains": list(toolchains), "gh": {"extensions": list(extensions)}}),
        encoding="utf-8")


@pytest.fixture
def extensions(gates, monkeypatch):
    """The gh gate's recorder plus a recorder for `gh.ensure_extensions`, answering `answers["ext"]`."""
    order, answers = gates
    asked = []

    def ensure_extensions(declared):
        order.append("gh extensions")
        asked.extend(str(e) for e in declared)
        return [(e, answers.get("ext", Outcome(State.INSTALLED))) for e in declared]
    monkeypatch.setattr(gh, "ensure_extensions", ensure_extensions)
    monkeypatch.setattr(hostinstall, "runs", lambda tool, env=None: True)
    return order, answers, asked


def test_declared_extensions_are_installed_after_the_gh_gate(extensions, tmp_path, capsys):
    # arrange
    order, _, asked = extensions
    _declare_extensions(tmp_path, ["gh"], ["github/gh-stack@v0.3.0", "dlvhdr/gh-dash"])

    # act
    rc = hosttools.install()

    # assert: each one reported in its own line
    assert rc == 0
    assert order == ["oras", "gh", "gh extensions"]
    assert asked == ["github/gh-stack@v0.3.0", "dlvhdr/gh-dash"]
    out = capsys.readouterr()
    assert "gh extension github/gh-stack@v0.3.0 installed" in out.out + out.err
    assert "gh extension dlvhdr/gh-dash installed" in out.out + out.err


def test_a_failed_extension_fails_the_command(extensions, tmp_path, capsys):
    # arrange
    _, answers, _ = extensions
    answers["ext"] = Outcome(State.FAILED, "gh extension install exited 1")
    _declare_extensions(tmp_path, ["gh"], ["github/gh-stack"])

    # act
    rc = hosttools.install()

    # assert
    assert rc == 1
    out = capsys.readouterr()
    assert "gh extension github/gh-stack: install failed: gh extension install exited 1" in out.out + out.err


@pytest.mark.parametrize("state, rc_expected", [(State.SKIPPED, 0), (State.FAILED, 1), (State.NO_ROUTE, 1)])
def test_extensions_are_skipped_and_said_so_when_the_gate_left_no_gh(extensions, tmp_path, capsys, state,
                                                                      rc_expected):
    # arrange
    _, answers, asked = extensions
    answers["gh"] = Outcome(state, "why")
    _declare_extensions(tmp_path, ["gh"], ["github/gh-stack"])

    # act
    rc = hosttools.install()

    # assert: the gate's own outcome decides the rc, and the skip is a line, not a silence
    assert rc == rc_expected
    assert asked == []
    out = capsys.readouterr()
    # a SKIPPED gate's own reason is the extensions' reason too (si#710): it says where to go instead
    why = "why" if state is State.SKIPPED else f"the gh gate left no gh that runs here ({state.value})"
    assert f"gh extensions skipped: {why}; not installed: github/gh-stack" in out.out + out.err


def test_extensions_are_skipped_when_an_installed_gh_does_not_run_here(extensions, tmp_path, monkeypatch,
                                                                       capsys):
    # arrange: winget's INSTALLED "open a new shell" - gh is there, but not for this process
    _, answers, asked = extensions
    answers["gh"] = Outcome(State.INSTALLED, "open a new shell so PATH picks gh up")
    monkeypatch.setattr(hostinstall, "runs", lambda tool, env=None: False)
    _declare_extensions(tmp_path, ["gh"], ["github/gh-stack"])

    # act
    rc = hosttools.install()

    # assert
    assert rc == 0 and asked == []
    out = capsys.readouterr()
    assert "gh extensions skipped" in out.out + out.err


def test_a_gh_that_gives_no_answer_fails_the_extensions_rather_than_skipping_them(extensions, tmp_path,
                                                                                 monkeypatch, capsys):
    # arrange (si#740): the gate found gh PRESENT, then its second `gh --version` gave no answer. That is
    # "could not ask", not "no gh here": the extensions are not installed, and the command must say so red.
    _, answers, asked = extensions
    answers["gh"] = Outcome(State.PRESENT)

    def silent(tool, env=None):
        raise hostinstall.NoAnswer("`gh --version` gave no answer within 30 s and was stopped")
    monkeypatch.setattr(hostinstall, "runs", silent)
    _declare_extensions(tmp_path, ["gh"], ["github/gh-stack"])

    # act
    rc = hosttools.install()

    # assert
    assert rc == 1 and asked == []
    out = capsys.readouterr()
    assert "gave no answer within 30 s" in out.out + out.err
    assert "not installed: github/gh-stack" in out.out + out.err


def test_no_gh_section_says_nothing_about_extensions(extensions, tmp_path, capsys):
    # arrange
    order, _, _ = extensions
    _declare(tmp_path, "gh")

    # act
    rc = hosttools.install()

    # assert
    assert rc == 0
    assert "gh extensions" not in order
    out = capsys.readouterr()
    assert "extension" not in out.out + out.err


def test_a_gh_section_without_the_gh_toolchain_is_reported_and_the_other_gates_still_run(extensions, tmp_path,
                                                                                         capsys):
    # arrange
    order, _, asked = extensions
    _declare_extensions(tmp_path, ["brew"], ["github/gh-stack"])

    # act
    rc = hosttools.install()

    # assert
    assert rc == 1
    assert order == ["brew", "oras"] and asked == []
    out = capsys.readouterr()
    assert "but 'gh' is not in 'toolchains:'" in out.out + out.err


def test_a_gh_that_is_not_logged_in_skips_the_extensions_without_failing_the_command(gates, tmp_path,
                                                                                      monkeypatch, capsys):
    # arrange: the real ensure_extensions, over a gh whose list answers rc 4 (measured: no token)
    monkeypatch.setattr(hostinstall, "runs", lambda tool, env=None: True)
    monkeypatch.setattr(gh, "run", lambda argv, timeout=None, **kw: Result(4, "", "gh auth login\n"))
    _declare_extensions(tmp_path, ["gh"], ["github/gh-stack@v0.3.0"])

    # act
    rc = hosttools.install()

    # assert
    assert rc == 0
    out = capsys.readouterr()
    assert "gh extension github/gh-stack@v0.3.0 skipped:" in out.out + out.err
    assert "gh auth login" in out.out + out.err


from simplon.kernel.run import Result  # noqa: E402


# --- si#710: the container route provisions nothing ------------------------------------------------------


def test_on_the_container_route_every_host_gate_is_skipped_and_says_so(monkeypatch, tmp_path, capsys):
    """firn measured it on 0.44.0: inside the kernel container gh.ensure() answered PRESENT (the image
    carries gh), and with GH_TOKEN exported every declared extension went `installed` - into the
    throwaway container, never onto the host. The REAL gates run here, over a gh that runs and answers
    every call; only `DELIVERY_ROUTE=inside`, which the launcher sets on its way into the container, says
    which route this is."""
    # arrange
    calls = []
    monkeypatch.setenv("DELIVERY_ROUTE", "inside")
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setenv("GH_TOKEN", "a token")
    monkeypatch.setattr(oras, "ensure_oras", lambda: None)
    monkeypatch.setattr(hostinstall, "runs", lambda tool, env=None: True)
    monkeypatch.setattr(gh, "run", lambda argv, **kw: calls.append(argv) or Result(0, "", ""))
    monkeypatch.setattr(hostinstall, "act", lambda argv, **kw: calls.append(argv) or "")
    monkeypatch.setattr(claudeplugins, "run", lambda argv, **kw: calls.append(argv) or Result(0, "", ""))
    monkeypatch.setattr(claudeplugins.shutil, "which", lambda name, path=None: f"/usr/bin/{name}")
    _declare_extensions(tmp_path, ["brew", "gh", "claude"], ["github/gh-stack@v0.3.0"])

    # act
    rc = hosttools.install()

    # assert: nothing ran, every gate said why and where to go instead, and the skip is not a failure
    out = capsys.readouterr()
    said = out.out + out.err
    assert rc == 0, said
    assert calls == [], f"the container route ran {calls}"
    route = "the container route installs nothing on the host; run support install on the venv route"
    for gate in ("brew skipped: ", "gh skipped: ", "gh extensions skipped: ", "Claude Code plugins"):
        assert gate in said, said
    assert said.count(route) == 4, said


def test_on_the_venv_route_the_gates_run_as_before(gates, tmp_path, monkeypatch):
    # arrange: the route the launcher takes on a host with a python3
    monkeypatch.setenv("DELIVERY_ROUTE", "venv")
    seen = []
    monkeypatch.setattr(gh, "ensure", lambda **kw: seen.append(kw) or Outcome(State.PRESENT))
    _declare(tmp_path, "gh")

    # act
    rc = hosttools.install()

    # assert
    assert rc == 0
    assert seen == [{"container": False}]


# --- si#900: the firn editor gates --------------------------------------------------------------------------

from pathlib import Path  # noqa: E402

from simplon.adapters import firnrelease  # noqa: E402
from simplon.tasks import firneditor  # noqa: E402

FIRN_TAG = "v0.19.0"


def _declare_firn(tmp_path, toolchains=("firn",), image=f"ghcr.io/marcozwyssig/firn:{FIRN_TAG}"):
    manifest = {"product": "sample", "words": 2, "toolchains": list(toolchains),
                "ci": {"build": {"tasks": {"model": {"command": "build:model", "with": {"image": image}}}}}}
    (tmp_path / "sample.yaml").write_text(yaml.safe_dump({"words": 2, **manifest}), encoding="utf-8")
    # si#930: no firn-workspace.toml, so the model command's folder is read for a `[java] registry`; it holds
    # no firn.toml at all here, as simplon's own root does not, and that is "no project", not "could not tell"
    (tmp_path / "repo").mkdir(exist_ok=True)


@pytest.fixture
def firn(gates, monkeypatch, tmp_path):
    """The three firn gates replaced by recorders; the release read counted. A developer's machine: no CI,
    the venv route, the runtime file under tmp_path."""
    for variable in ("CI", "GITHUB_ACTIONS", "DELIVERY_ROUTE"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    order, answers = gates
    reads = []
    monkeypatch.setattr(firnrelease, "read",
                        lambda tag: reads.append(tag) or firnrelease.Release(tag, {}))

    def extension(tag, release_of, scratch):
        order.append("firn extension")
        assert Path(scratch).is_dir()
        try:
            release_of()
        except firnrelease.ReleaseUnreadable as e:  # as the real gate does
            return Outcome(State.FAILED, str(e))
        return answers.get("firn extension", Outcome(State.PRESENT))

    def runtime(choice, tag, release_of, root, *, image):
        order.append("firn runtime")
        assert image == f"ghcr.io/marcozwyssig/firn:{FIRN_TAG}", image
        release_of()
        outcome = answers.get("firn runtime", Outcome(State.PRESENT))
        return outcome, (None if outcome.state is State.FAILED else root / "build/tools/bin/firn-docker")

    def workspace(root, product, binary, data, *, docker):
        order.append("firn workspace")
        assert docker is (choice_runtime(binary) == "docker")
        return answers.get("firn workspace", Outcome(State.PRESENT))

    monkeypatch.setattr(firneditor, "extension_gate", extension)
    monkeypatch.setattr(firneditor, "runtime_gate", runtime)
    monkeypatch.setattr(firneditor, "workspace_gate", workspace)
    return order, answers, reads


FIRN_GATES = ["firn extension", "firn runtime", "firn workspace"]


def choice_runtime(binary):
    """The runtime the fake runtime gate's target stands for."""
    return "docker" if Path(binary).name == "firn-docker" else "local"


def test_firn_not_declared_says_nothing_and_reads_nothing(firn, tmp_path, capsys):
    # arrange: a firn image in the commands, but no `firn` toolchain
    order, _, reads = firn
    _declare_firn(tmp_path, toolchains=())

    # act
    rc = hosttools.install()

    # assert
    said = capsys.readouterr()
    assert rc == 0
    assert not set(FIRN_GATES) & set(order)
    assert reads == []
    assert "firn" not in said.out + said.err
    assert not firneditor.runtime_file().exists()


def test_a_runtime_flag_with_firn_not_declared_is_one_line_saying_it_was_ignored(firn, tmp_path, capsys):
    # arrange
    order, _, reads = firn
    _declare_firn(tmp_path, toolchains=())

    # act
    rc = hosttools.install(firn_runtime="docker")

    # assert: said once, and nothing stored or read
    out = "".join(capsys.readouterr())
    assert rc == 0, out
    assert out.count("--firn-runtime docker ignored: `firn` is not in toolchains:") == 1, out
    assert not set(FIRN_GATES) & set(order) and reads == []
    assert not firneditor.runtime_file().exists()


def test_container_route_skips_all_three_firn_gates_without_reading(firn, tmp_path, monkeypatch, capsys):
    # arrange: and a manifest whose pin is broken, to show it is not even read
    order, _, reads = firn
    monkeypatch.setenv("DELIVERY_ROUTE", "inside")
    _declare_firn(tmp_path, image="ghcr.io/marcozwyssig/firn")

    # act
    rc = hosttools.install()

    # assert
    said = capsys.readouterr()
    out = said.out + said.err
    assert rc == 0, out
    assert not set(FIRN_GATES) & set(order)
    assert reads == []
    for gate in FIRN_GATES:
        assert f"{gate} skipped: {hostinstall.CONTAINER_ROUTE_SKIP}" in out, out


def test_ci_skips_all_three_firn_gates(firn, tmp_path, monkeypatch, capsys):
    # arrange
    order, _, reads = firn
    monkeypatch.setenv("CI", "true")
    _declare_firn(tmp_path)

    # act
    rc = hosttools.install(firn_runtime="docker")

    # assert
    out = "".join(capsys.readouterr())
    assert rc == 0, out
    assert not set(FIRN_GATES) & set(order)
    assert reads == []
    assert not firneditor.runtime_file().exists()
    for gate in FIRN_GATES:
        assert f"{gate} skipped: CI=true: editor tools are for a machine somebody develops on" in out, out
    assert out.count("--firn-runtime docker ignored: the firn editor gates are skipped (CI=true") == 1, out


def test_a_runtime_flag_on_the_container_route_is_said_to_be_ignored(firn, tmp_path, monkeypatch, capsys):
    # arrange
    order, _, reads = firn
    monkeypatch.setenv("DELIVERY_ROUTE", "inside")
    _declare_firn(tmp_path)

    # act
    rc = hosttools.install(firn_runtime="local")

    # assert
    out = "".join(capsys.readouterr())
    assert rc == 0, out
    assert out.count(f"--firn-runtime local ignored: the firn editor gates are skipped "
                     f"({hostinstall.CONTAINER_ROUTE_SKIP})") == 1, out
    assert not set(FIRN_GATES) & set(order) and reads == []
    assert not firneditor.runtime_file().exists()


def test_a_vsix_scratch_directory_that_cannot_be_made_fails_the_extension_and_the_others_still_run(
        firn, tmp_path, monkeypatch, capsys):
    # arrange
    order, _, _ = firn

    def refuse(*args, **kwargs):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(firneditor.tempfile, "TemporaryDirectory", refuse)
    _declare_firn(tmp_path)

    # act
    rc = hosttools.install(firn_runtime="docker")

    # assert
    out = "".join(capsys.readouterr())
    assert rc == 1, out
    assert order[-2:] == ["firn runtime", "firn workspace"]
    assert "firn extension: install failed: could not make a scratch directory for the .vsix" in out, out
    assert "No space left on device" in out, out


def test_a_failing_firn_gate_fails_install_but_every_gate_runs(firn, tmp_path, capsys):
    # arrange
    order, answers, reads = firn
    answers["firn extension"] = Outcome(State.FAILED, "`code` is not on PATH")
    _declare_firn(tmp_path)

    # act
    rc = hosttools.install(firn_runtime="docker")

    # assert: in order, after the existing gates, and the release read once for all of them
    out = "".join(capsys.readouterr())
    assert rc == 1
    assert order[-3:] == FIRN_GATES
    assert reads == [FIRN_TAG]
    assert "firn extension: install failed: `code` is not on PATH" in out, out


def test_the_run_names_runtime_and_source(firn, tmp_path, capsys):
    # arrange
    _declare_firn(tmp_path)

    # act
    rc = hosttools.install(firn_runtime="docker")

    # assert
    out = "".join(capsys.readouterr())
    assert rc == 0, out
    assert "firn runtime: docker (flag)" in out, out


def test_a_failed_runtime_gate_leaves_the_workspace_unwritten_and_says_why(firn, tmp_path, capsys):
    # arrange
    order, answers, _ = firn
    answers["firn runtime"] = Outcome(State.FAILED, "the docker daemon does not answer")
    _declare_firn(tmp_path)

    # act
    rc = hosttools.install(firn_runtime="docker")

    # assert
    out = "".join(capsys.readouterr())
    assert rc == 1
    assert order[-2:] == ["firn extension", "firn runtime"]
    assert "firn workspace: not written" in out and "runtime gate" in out, out


def test_a_runtime_that_cannot_be_chosen_fails_the_runtime_and_still_runs_the_extension(firn, tmp_path, capsys):
    # arrange
    order, _, _ = firn
    _declare_firn(tmp_path)

    # act
    rc = hosttools.install(firn_runtime="podman")

    # assert
    out = "".join(capsys.readouterr())
    assert rc == 1
    assert order[-1] == "firn extension"
    assert "firn runtime: could not be chosen: unknown firn runtime 'podman'" in out, out
    assert "firn runtime: install failed" not in out, out
    assert "firn workspace: not written" in out, out


def test_an_unreadable_release_with_no_flag_fails_the_runtime_never_docker(firn, tmp_path, monkeypatch, capsys):
    # arrange: no flag, nothing stored, and the release cannot be read
    order, _, _ = firn
    calls = []

    def unreadable(tag):
        calls.append(tag)
        raise firnrelease.ReleaseUnreadable(f"could not read firn's release {tag}")
    monkeypatch.setattr(firnrelease, "read", unreadable)
    _declare_firn(tmp_path)

    # act
    rc = hosttools.install()

    # assert: the failed read is not repeated within the run
    out = "".join(capsys.readouterr())
    assert rc == 1
    assert "firn runtime: could not be chosen: could not read firn's release v0.19.0" in out, out
    assert "firn runtime: docker" not in out
    assert calls == [FIRN_TAG]


def test_a_broken_pin_is_one_failed_line_naming_the_gates_not_run(firn, tmp_path, capsys):
    # arrange
    order, _, reads = firn
    _declare_firn(tmp_path, image="ghcr.io/marcozwyssig/firn")

    # act
    rc = hosttools.install()

    # assert
    out = "".join(capsys.readouterr())
    assert rc == 1
    assert not set(FIRN_GATES) & set(order)
    assert reads == []
    assert "which has no tag" in out and "not run: firn extension, firn runtime, firn workspace" in out, out


def test_a_failed_workspace_gate_fails_install(firn, tmp_path, capsys):
    # arrange
    order, answers, _ = firn
    answers["firn workspace"] = Outcome(State.FAILED, "written but not git-ignored")
    _declare_firn(tmp_path)

    # act
    rc = hosttools.install(firn_runtime="docker")

    # assert
    out = "".join(capsys.readouterr())
    assert rc == 1
    assert order[-3:] == FIRN_GATES
    assert "firn workspace: install failed: written but not git-ignored" in out, out


def test_a_workspace_gate_that_refuses_is_reported_failed(firn, tmp_path, monkeypatch, capsys):
    # arrange: `projects` refuses a folder firn-workspace.toml lists and the disk does not have
    order, _, _ = firn

    def refuse(root, product, binary, data, *, docker):
        order.append("firn workspace")
        raise ValueError("project folder src/gone (from firn-workspace.toml) does not exist")
    monkeypatch.setattr(firneditor, "workspace_gate", refuse)
    _declare_firn(tmp_path)

    # act
    rc = hosttools.install(firn_runtime="docker")

    # assert
    out = "".join(capsys.readouterr())
    assert rc == 1
    assert "firn workspace: install failed: project folder src/gone" in out, out


def _with_java_functions(tmp_path):
    """si#930: the model folder declares Java functions: a `[java] registry` with javamodel switched on."""
    (tmp_path / "repo" / "firn.toml").write_text('name = "sample"\nkernel_templates = ["javamodel"]\n\n'
                                        '[java]\nregistry = "demo.FirnRegistry"\n', encoding="utf-8")


def test_with_java_functions_the_runtime_is_skipped_and_the_flag_ignored(firn, tmp_path, monkeypatch, capsys):
    # arrange: the aggregate gate recorded; the runtime gate would record itself if it ran
    order, _, _ = firn
    seen = []

    def aggregate(root, product, data, source, tag, folders, workspace, found):
        order.append("firn workspace")
        seen.append([m.name for m in found])
        return Outcome(State.PRESENT, "the aggregate")
    monkeypatch.setattr(firneditor, "aggregate_gate", aggregate)
    _declare_firn(tmp_path)
    _with_java_functions(tmp_path)

    # act
    rc = hosttools.install(firn_runtime="local")

    # assert: no runtime chosen, stored or run; the runtime's line says why, in SKIPPED's words
    out = "".join(capsys.readouterr())
    assert rc == 0, out
    assert "firn runtime" not in order and order[-2:] == ["firn extension", "firn workspace"]
    assert seen == [["sample"]]
    assert "--firn-runtime local ignored: the editor runs editor/build/firn/firn" in out, out
    assert "firn runtime skipped: the editor runs editor/build/firn/firn" in out, out
    assert not firneditor.runtime_file().exists()


def test_a_project_whose_firn_toml_cannot_be_read_fails_the_workspace_not_none(firn, tmp_path, capsys):
    # arrange: "could not tell" must not read as "no Java functions"
    order, _, _ = firn
    _declare_firn(tmp_path)
    (tmp_path / "repo" / "firn.toml").write_text("name = [", encoding="utf-8")

    # act
    rc = hosttools.install(firn_runtime="docker")

    # assert
    out = "".join(capsys.readouterr())
    assert rc == 1
    assert "firn workspace" not in order
    assert "firn workspace: install failed: could not tell which projects carry Java functions" in out, out
    assert "firn.toml cannot be read" in out, out


# --- si#924: a host that says it has no VS Code -----------------------------------------------------------------

def _store_editor(value):
    path = firneditor.editor_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")
    return path


def test_editor_none_skips_extension_and_workspace_and_runs_the_runtime(firn, tmp_path, capsys):
    # arrange: the extension would fail on this host
    order, answers, _ = firn
    answers["firn extension"] = Outcome(State.NO_ROUTE, "`code` is not on PATH")
    _declare_firn(tmp_path)

    # act
    rc = hosttools.install(firn_runtime="docker", firn_editor="none")

    # assert: green, the choice stored, and each skip names the store
    out = "".join(capsys.readouterr())
    store = firneditor.editor_file()
    assert rc == 0, out
    assert [g for g in order if g in FIRN_GATES] == ["firn runtime"]
    assert store.read_text() == "none\n"
    assert "firn editor: none (flag)" in out, out
    for gate in ("firn extension", "firn workspace"):
        assert f"{gate} skipped: {store} says this host has no VS Code" in out, out
    assert "nothing was checked" not in out, out


def test_a_stored_editor_none_holds_without_the_flag_until_code_replaces_it(firn, tmp_path, capsys):
    # arrange
    order, _, _ = firn
    store = _store_editor("none\n")
    _declare_firn(tmp_path)

    # act
    first = hosttools.install(firn_runtime="docker")
    ran_first = [g for g in order if g in FIRN_GATES]
    said = "".join(capsys.readouterr())
    order.clear()
    second = hosttools.install(firn_editor="code")

    # assert
    assert (first, second) == (0, 0)
    assert "firn editor: none (stored)" in said, said
    assert ran_first == ["firn runtime"]
    assert [g for g in order if g in FIRN_GATES] == FIRN_GATES
    assert store.read_text() == "code\n"


def test_with_nothing_said_the_editor_is_code_and_nothing_is_stored(firn, tmp_path, capsys):
    # arrange
    order, _, _ = firn
    _declare_firn(tmp_path)

    # act
    rc = hosttools.install(firn_runtime="docker")

    # assert
    out = "".join(capsys.readouterr())
    assert rc == 0, out
    assert "firn editor: code (default)" in out, out
    assert order[-3:] == FIRN_GATES
    assert not firneditor.editor_file().exists()


def test_editor_none_does_not_hide_a_failed_runtime(firn, tmp_path, capsys):
    # arrange
    _, answers, _ = firn
    answers["firn runtime"] = Outcome(State.FAILED, "the docker daemon does not answer")
    _declare_firn(tmp_path)

    # act
    rc = hosttools.install(firn_runtime="docker", firn_editor="none")

    # assert: only the runtime failed; the workspace was never wanted
    err = capsys.readouterr().err
    assert rc == 1
    assert err.splitlines()[-1].endswith("support install: 1 gate(s) failed: firn runtime"), err


@pytest.mark.parametrize("flag, stored", [("vim", None), ("", "vim\n"), ("", "none")])
def test_an_editor_that_cannot_be_chosen_is_red_and_still_runs_the_runtime(firn, tmp_path, capsys, flag, stored):
    # arrange: a typo in the flag, or a store that holds something else, must not buy a skip
    order, _, _ = firn
    if stored is not None:
        _store_editor(stored)
    _declare_firn(tmp_path)

    # act
    rc = hosttools.install(firn_runtime="docker", firn_editor=flag)

    # assert
    err = capsys.readouterr().err
    assert rc == 1
    assert [g for g in order if g in FIRN_GATES] == ["firn runtime"]
    assert "firn editor: could not be chosen: " in err and "code | none" in err, err
    assert "not run: firn extension, firn workspace" in err, err
    assert err.splitlines()[-1].endswith("support install: 1 gate(s) failed: firn editor"), err
    if flag:
        assert not firneditor.editor_file().exists()


def test_editor_none_with_java_functions_ends_on_a_warning_that_nothing_was_checked(
        firn, tmp_path, monkeypatch, capsys):
    # arrange: the runtime is skipped for Java functions, so `none` leaves no gate at all
    order, _, reads = firn
    monkeypatch.setattr(firneditor, "aggregate_gate", lambda *a: order.append("firn workspace"))
    _declare_firn(tmp_path)
    _with_java_functions(tmp_path)

    # act
    rc = hosttools.install(firn_editor="none")

    # assert: not red, and not a pass either
    said = capsys.readouterr()
    out = said.out + said.err
    assert rc == 0, out
    assert not set(FIRN_GATES) & set(order) and reads == []
    for gate in FIRN_GATES:
        assert f"{gate} skipped: " in out, out
    assert "firn editor: nothing was checked or installed, all 3 gates were skipped" in (
        (said.err or said.out).splitlines()[-1]), out


def test_editor_none_still_fails_a_firn_toml_that_cannot_be_read(firn, tmp_path, capsys):
    # arrange: "could not tell which binary an editor needs" is not a skip
    _declare_firn(tmp_path)
    (tmp_path / "repo" / "firn.toml").write_text("name = [", encoding="utf-8")

    # act
    rc = hosttools.install(firn_runtime="docker", firn_editor="none")

    # assert
    out = "".join(capsys.readouterr())
    assert rc == 1
    assert "firn workspace: install failed: could not tell which projects carry Java functions" in out, out


@pytest.mark.parametrize("ci, toolchains, why", [
    ("true", ("firn",), "the firn editor gates are skipped (CI=true"),
    ("", (), "`firn` is not in toolchains:")])
def test_an_editor_flag_where_no_firn_gate_runs_is_said_to_be_ignored(
        firn, tmp_path, monkeypatch, capsys, ci, toolchains, why):
    # arrange
    monkeypatch.setenv("CI", ci)
    _declare_firn(tmp_path, toolchains=toolchains)

    # act
    rc = hosttools.install(firn_editor="none")

    # assert
    out = "".join(capsys.readouterr())
    assert rc == 0, out
    assert out.count(f"--firn-editor none ignored: {why}") == 1, out
    assert not firneditor.editor_file().exists()


@pytest.mark.parametrize("editor", ["vim", "none", "code"])
def test_a_firn_toml_that_cannot_be_read_is_said_whatever_else_failed(firn, tmp_path, capsys, editor):
    # arrange: a runtime gate that failed too, which used to answer for the workspace
    _, answers, _ = firn
    answers["firn runtime"] = Outcome(State.FAILED, "the docker daemon does not answer")
    _declare_firn(tmp_path)
    (tmp_path / "repo" / "firn.toml").write_text("name = [", encoding="utf-8")

    # act
    rc = hosttools.install(firn_runtime="docker", firn_editor=editor)

    # assert: one run names every cause
    err = capsys.readouterr().err
    assert rc == 1
    assert "firn runtime: install failed: the docker daemon does not answer" in err, err
    assert "firn workspace: install failed: could not tell which projects carry Java functions" in err, err
    assert ("unknown firn editor 'vim'" in err) is (editor == "vim"), err


def test_a_host_with_no_home_at_all_is_red_with_the_way_out_not_a_traceback(firn, tmp_path, monkeypatch, capsys):
    # arrange: no XDG_CONFIG_HOME, no HOME, and a uid without a passwd entry; Java functions, so that only the
    # editor's store is asked for
    def no_home():
        raise RuntimeError("Could not determine home directory.")
    monkeypatch.delenv("XDG_CONFIG_HOME")
    monkeypatch.delenv("HOME", raising=False)
    monkeypatch.setattr(firneditor.Path, "home", no_home)
    _declare_firn(tmp_path)
    _with_java_functions(tmp_path)

    # act
    rc = hosttools.install()

    # assert
    err = capsys.readouterr().err
    assert rc == 1
    assert "firn editor: could not be chosen: " in err and "set XDG_CONFIG_HOME" in err, err


# --- si#921: the uv and node host toolchains ------------------------------------------------------------------

from simplon.adapters import nodetool, uvtool  # noqa: E402


def _declare_node(tmp_path, toolchains, node=None):
    data = {"product": "sample", "words": 2, "toolchains": list(toolchains)}
    if node is not None:
        data["node"] = node
    (tmp_path / "sample.yaml").write_text(yaml.safe_dump({"words": 2, **data}), encoding="utf-8")


@pytest.fixture
def host_tools(gates, monkeypatch):
    """The brew/gh recorders plus recorders for the uv and node gates; node records the version it was asked."""
    order, answers = gates
    versions = []

    def uv_ensure(**kw):
        order.append("uv")
        return answers.get("uv", Outcome(State.PRESENT))

    def node_ensure(version, **kw):
        order.append("node")
        versions.append(version)
        return answers.get("node", Outcome(State.INSTALLED))
    monkeypatch.setattr(uvtool, "ensure", uv_ensure)
    monkeypatch.setattr(nodetool, "ensure", node_ensure)
    return order, answers, versions


def test_undeclared_uv_and_node_are_not_asked_and_say_nothing(host_tools, tmp_path, capsys):
    # arrange
    order, _, _ = host_tools
    _declare(tmp_path, "gh")

    # act
    rc = hosttools.install()

    # assert
    assert rc == 0
    assert "uv" not in order and "node" not in order
    out = capsys.readouterr()
    assert "uv" not in out.out + out.err and "node" not in out.out + out.err


def test_declared_uv_and_node_are_one_line_each_after_gh(host_tools, tmp_path, capsys):
    # arrange
    order, _, versions = host_tools
    _declare_node(tmp_path, ["gh", "uv", "node"], {"version": "26.13.0"})

    # act
    rc = hosttools.install()

    # assert: after gh, at the version the manifest declares, each reported in its own line
    assert rc == 0
    assert order == ["oras", "gh", "uv", "node"]
    assert versions == ["26.13.0"]
    said = capsys.readouterr()
    said = said.out + said.err
    assert said.count("uv is present") == 1
    assert said.count("node installed") == 1


def test_a_broken_node_section_fails_install_naming_it_and_every_other_gate_runs(host_tools, tmp_path, capsys):
    # arrange: node declared, no version
    order, _, versions = host_tools
    _declare_node(tmp_path, ["brew", "gh", "uv", "node"])

    # act
    rc = hosttools.install()

    # assert: the section is named, node is not asked, and every other gate still ran
    assert rc == 1
    assert order == ["brew", "oras", "gh", "uv"]
    assert versions == []
    said = capsys.readouterr()
    said = said.out + said.err
    assert "there is no `node: { version:" in said
    assert "node skipped" in said


def test_a_node_section_without_the_toolchain_fails_install_and_the_others_still_run(host_tools, tmp_path,
                                                                                      capsys):
    # arrange
    order, _, _ = host_tools
    _declare_node(tmp_path, ["uv"], {"version": "26.13.0"})

    # act
    rc = hosttools.install()

    # assert
    assert rc == 1
    assert order == ["oras", "uv"]
    said = capsys.readouterr()
    assert "`node:` is set but `node` is not in `toolchains:`" in said.out + said.err


@pytest.mark.parametrize("name", ["uv", "node"])
def test_a_failed_uv_or_node_gate_fails_install_and_the_later_gates_run(host_tools, tmp_path, name):
    # arrange
    order, answers, _ = host_tools
    answers[name] = Outcome(State.FAILED, "checksum mismatch")
    _declare_node(tmp_path, ["gh", "uv", "node"], {"version": "26.13.0"})

    # act
    rc = hosttools.install()

    # assert
    assert rc == 1
    assert order == ["oras", "gh", "uv", "node"]


def test_on_the_container_route_uv_and_node_are_skipped_and_say_so(monkeypatch, tmp_path, capsys):
    """The REAL uv and node gates: on the container route they download nothing and say where to go."""
    # arrange
    monkeypatch.setenv("DELIVERY_ROUTE", "inside")
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(oras, "ensure_oras", lambda: None)
    _declare_node(tmp_path, ["uv", "node"], {"version": "26.13.0"})

    # act
    rc = hosttools.install()

    # assert
    said = capsys.readouterr()
    said = said.out + said.err
    assert rc == 0, said
    route = hostinstall.CONTAINER_ROUTE_SKIP
    assert f"uv skipped: {route}" in said
    assert f"node skipped: {route}" in said


def test_a_node_version_that_is_not_a_release_fails_install_naming_it(host_tools, tmp_path, capsys):
    # arrange
    order, _, versions = host_tools
    _declare_node(tmp_path, ["uv", "node"], {"version": "26"})

    # act
    rc = hosttools.install()

    # assert
    assert rc == 1
    assert order == ["oras", "uv"] and versions == []
    said = capsys.readouterr()
    assert "is not a release of the form x.y.z" in said.out + said.err


def test_a_broken_toolchains_list_is_not_followed_by_a_node_error_it_caused(host_tools, tmp_path, capsys):
    # arrange: `toolchains:` refused (unknown name), so `node:` would otherwise read as "not in toolchains:"
    order, _, versions = host_tools
    _declare_node(tmp_path, ["nod"], {"version": "26.13.0"})

    # act
    rc = hosttools.install()

    # assert: one error, the list's own
    assert rc == 1
    assert versions == []
    said = capsys.readouterr()
    said = said.out + said.err
    assert "is not a toolchain the kernel supports" in said
    assert "not in `toolchains:`" not in said


# --- si#935: the system packages gate -----------------------------------------------------------------------

from simplon.adapters import systempackages  # noqa: E402


def _declare_system_packages(tmp_path, toolchains, section):
    data = {"product": "sample", "words": 2, "toolchains": list(toolchains), "system_packages": section}
    (tmp_path / "sample.yaml").write_text(yaml.safe_dump({"words": 2, **data}), encoding="utf-8")


@pytest.fixture
def system_packages(gates, monkeypatch):
    """The brew/gh recorders plus a recorder for the system packages gate; it records what it was handed."""
    order, answers = gates
    handed = []

    def ensure(declared, **kw):
        order.append("system packages")
        handed.append((declared, kw))
        return answers.get("system packages", Outcome(State.PRESENT, "1 apt package"))
    monkeypatch.setattr(systempackages, "ensure", ensure)
    return order, answers, handed


def test_system_packages_run_after_brew_and_before_oras(system_packages, tmp_path, capsys):
    # arrange
    order, _, handed = system_packages
    _declare_system_packages(tmp_path, ["brew", "gh"], {"apt": ["libpango-1.0-0"]})

    # act
    rc = hosttools.install()

    # assert: after brew, so a Mac's brew route has a Homebrew; handed the section as read, on the venv route
    assert rc == 0
    assert order[:3] == ["brew", "system packages", "oras"]
    assert handed == [({"apt": (systempackages.Package("libpango-1.0-0"),)}, {"container": False})]
    said = capsys.readouterr()
    assert "system packages is present (1 apt package)" in said.out + said.err


def test_no_system_packages_section_says_nothing_and_asks_nothing(tmp_path, capsys, monkeypatch):
    """The REAL gate with no section: OFF, which asks no tool and says nothing."""
    # arrange
    monkeypatch.setattr(oras, "ensure_oras", lambda: None)
    asked = []
    monkeypatch.setattr(systempackages, "missing_apt", lambda *a: asked.append(a) or ())
    monkeypatch.setattr(systempackages, "missing_brew", lambda *a: asked.append(a) or ())
    _declare(tmp_path)

    # act
    rc = hosttools.install()

    # assert
    assert rc == 0
    assert asked == []
    said = capsys.readouterr()
    assert "system packages" not in said.out + said.err


@pytest.mark.parametrize("state", [State.NO_ROUTE, State.FAILED])
def test_a_red_system_packages_gate_fails_install_and_the_later_gates_run(system_packages, tmp_path, capsys,
                                                                          state):
    # arrange
    order, answers, _ = system_packages
    answers["system packages"] = Outcome(state, "apt-get exited 100")
    _declare_system_packages(tmp_path, ["gh"], {"apt": ["libpango-1.0-0"]})

    # act
    rc = hosttools.install()

    # assert
    assert rc == 1
    assert order == ["system packages", "oras", "gh"]
    said = capsys.readouterr()
    assert "system packages: " in said.out + said.err


def test_a_skipped_system_packages_gate_fails_nothing(system_packages, tmp_path, capsys):
    # arrange
    _, answers, _ = system_packages
    answers["system packages"] = Outcome(State.SKIPPED, "the manifest declares no apt packages; nothing "
                                                        "installed for this platform")
    _declare_system_packages(tmp_path, [], {"brew": ["pango"]})

    # act
    rc = hosttools.install()

    # assert
    assert rc == 0
    said = capsys.readouterr()
    assert "system packages skipped: the manifest declares no apt packages" in said.out + said.err


def test_a_broken_system_packages_section_fails_install_naming_it_and_every_other_gate_runs(system_packages,
                                                                                             tmp_path, capsys):
    # arrange: a string, not a mapping of manager to list
    order, _, handed = system_packages
    _declare_system_packages(tmp_path, ["gh"], "libpango")

    # act
    rc = hosttools.install()

    # assert: the section is named, the gate is not asked, every other gate still ran
    assert rc == 1
    assert handed == []
    assert order == ["oras", "gh"]
    said = capsys.readouterr()
    assert "'system_packages:' must be a mapping" in said.out + said.err


def test_on_the_container_route_system_packages_are_skipped_and_say_so(monkeypatch, tmp_path, capsys):
    """The REAL gate on the container route: it asks no probe and says where to go."""
    # arrange
    monkeypatch.setenv("DELIVERY_ROUTE", "inside")
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(oras, "ensure_oras", lambda: None)
    asked = []
    monkeypatch.setattr(systempackages, "missing_apt", lambda *a: asked.append(a) or ())
    _declare_system_packages(tmp_path, [], {"apt": ["libpango-1.0-0"]})

    # act
    rc = hosttools.install()

    # assert
    said = capsys.readouterr()
    said = said.out + said.err
    assert rc == 0, said
    assert asked == []
    assert f"system packages skipped: {hostinstall.CONTAINER_ROUTE_SKIP}" in said


# --- si#923: a failed run says which gates failed, last ------------------------------------------------------

def test_a_failed_run_ends_on_one_error_naming_the_failed_gate(firn, tmp_path, capsys):
    # arrange: the measured case - the extension fails early, the later firn gates are fine
    _, answers, _ = firn
    answers["firn extension"] = Outcome(State.FAILED, "`code` is not on PATH")
    _declare_firn(tmp_path)

    # act
    rc = hosttools.install(firn_runtime="docker")

    # assert: the last thing said is the verdict, on stderr, not the last gate's green line
    err = capsys.readouterr().err
    assert rc == 1
    assert err.splitlines()[-1].endswith("support install: 1 gate(s) failed: firn extension"), err


def test_the_closing_error_counts_and_names_every_failed_gate_in_run_order(gates, tmp_path, capsys):
    # arrange
    _, answers = gates
    answers["brew"] = Outcome(State.FAILED, "install.sh exited 1")
    answers["gh"] = Outcome(State.NO_ROUTE, "no brew, winget or apt")
    _declare(tmp_path, "brew", "gh")

    # act
    rc = hosttools.install()

    # assert
    err = capsys.readouterr().err
    assert rc == 1
    assert err.splitlines()[-1].endswith("support install: 2 gate(s) failed: brew, gh"), err


def test_a_green_run_says_no_closing_verdict(gates, tmp_path, capsys):
    # arrange
    _declare(tmp_path, "brew", "gh")

    # act
    rc = hosttools.install()

    # assert
    said = capsys.readouterr()
    assert rc == 0
    assert "gate(s) failed" not in said.out + said.err


def test_the_closing_error_names_each_failed_firn_gate_as_it_printed_itself(firn, tmp_path, capsys):
    # arrange: two of the three firn editor gates fail; each says so under its own name
    _, answers, _ = firn
    answers["firn extension"] = Outcome(State.FAILED, "`code` is not on PATH")
    answers["firn workspace"] = Outcome(State.FAILED, "not writable")
    _declare_firn(tmp_path)

    # act
    rc = hosttools.install(firn_runtime="docker")

    # assert: the verdict counts and names the gates the run printed, not their umbrella
    err = capsys.readouterr().err
    assert rc == 1
    assert "firn workspace: install failed" in err, err
    assert err.splitlines()[-1].endswith("support install: 2 gate(s) failed: firn extension, firn workspace"), err


def test_the_closing_error_names_the_claude_gate_as_it_printed_itself(gates, tmp_path, monkeypatch, capsys):
    # arrange: the claude toolchain's gate fails
    _declare(tmp_path, "claude")
    monkeypatch.setattr(claudeplugins, "step", lambda container: claudeplugins.Outcome(
        claudeplugins.State.FAILED, "marketplace unreachable"))

    # act
    rc = hosttools.install()

    # assert
    said = capsys.readouterr()
    assert rc == 1
    assert "Claude Code plugins: the set is INCOMPLETE" in said.out + said.err, said
    assert said.err.splitlines()[-1].endswith("support install: 1 gate(s) failed: Claude Code plugins"), said
