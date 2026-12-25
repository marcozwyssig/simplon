"""si#935: the `system packages` host gate. A probe that cannot answer is never "missing" (si#740).

The dpkg-query fake answers as measured on Debian 13.8 (2026-12-02): one stdout line per known name,
`dpkg-query: no packages found matching <name>` on stderr per unknown name, rc 1 if any is unknown. The brew
fake follows the brief's reading of `brew list --versions`, which is NOT measured on a Mac. AAA throughout.
"""
from __future__ import annotations

from typing import Callable

import pytest

from simplon.adapters import hostinstall, systempackages
from simplon.adapters.hostinstall import Outcome, State
from simplon.adapters.systempackages import Package
from simplon.kernel.run import Result

APT = {"apt": (Package("libpango-1.0-0"), Package("fonts-liberation"))}
BREW = {"brew": (Package("pango"),)}
BOTH_INSTALLED = {"libpango-1.0-0": ("installed", "1.56.3-1"), "fonts-liberation": ("installed", "1:2.1.5-3")}


def _have(*names: str) -> Callable[[str], str | None]:
    return lambda tool: f"/usr/bin/{tool}" if tool in names else None


DEBIAN = {"system": "Linux", "euid": 1000, "env": {}, "have": _have("apt-get", "dpkg-query", "sudo")}
MACOS = {"system": "Darwin", "euid": 501, "env": {}, "have": _have("brew")}


class Dpkg:
    """A dpkg-query that answers as measured; records `(argv, kw)` in `calls`.

    It also answers `apt-cache pkgnames -- <prefix>` (recorded in `lookups`) as measured on Debian 13.8
    (2026-12-02): every archive name that starts with the prefix, literally (no regex: `lib.*` lists
    nothing), rc 0 also when nothing matches. `archive` None means every name asked about is a package."""

    def __init__(self, installed: dict[str, tuple[str, str]] | None = None,
                 archive: set[str] | None = None) -> None:
        self.installed = dict(installed or {})
        self.archive = archive
        self.calls: list[tuple[list[str], dict[str, object]]] = []
        self.lookups: list[tuple[list[str], dict[str, object]]] = []

    def __call__(self, argv: list[str], **kw: object) -> Result:
        if argv[:2] == ["apt-cache", "pkgnames"]:
            self.lookups.append((list(argv), kw))
            prefix = argv[-1]
            archive = {prefix, prefix + "-doc"} if self.archive is None else self.archive
            return Result(0, "".join(f"{name}\n" for name in sorted(archive) if name.startswith(prefix)), "")
        self.calls.append((list(argv), kw))
        names = argv[3:]
        out = [f"{name} {self.installed[name][0]} {self.installed[name][1]}" for name in names
               if name in self.installed]
        err = [f"dpkg-query: no packages found matching {name}" for name in names if name not in self.installed]
        return Result(1 if err else 0, "".join(line + "\n" for line in out), "".join(line + "\n" for line in err))


class Brew:
    """`brew list --versions <names>` as the brief reads it: a line per installed name, rc 1 if any is not."""

    def __init__(self, installed: set[str] | None = None) -> None:
        self.installed = set(installed or ())
        self.calls: list[tuple[list[str], dict[str, object]]] = []

    def __call__(self, argv: list[str], **kw: object) -> Result:
        self.calls.append((list(argv), kw))
        names = argv[3:]
        out = "".join(f"{name} 1.54.0\n" for name in names if name in self.installed)
        return Result(0 if all(name in self.installed for name in names) else 1, out, "")


class Act:
    """Records every install argv; answers "" or the reason `fail` names for that argv. On success it may
    move the packages it was asked for into the probe fake's installed set."""

    def __init__(self, fail: dict[str, str] | None = None, into: Dpkg | Brew | None = None) -> None:
        self.fail = fail or {}
        self.into = into
        self.calls: list[list[str]] = []

    def __call__(self, argv: list[str], timeout_s: float = hostinstall.INSTALL_TIMEOUT_S, env=None) -> str:
        self.calls.append(list(argv))
        reason = self.fail.get(" ".join(argv), "")
        if reason or self.into is None:
            return reason
        if "install" in argv:
            for word in argv[argv.index("install") + 1:]:
                if word.startswith("-"):
                    continue
                name, _, version = word.partition("=")
                if isinstance(self.into, Dpkg):
                    self.into.installed[name] = ("installed", version or "1.0")
                else:
                    self.into.installed.add(name)
        return ""


@pytest.fixture
def dpkg() -> Dpkg:
    return Dpkg()


@pytest.fixture
def act(monkeypatch) -> Act:
    fake = Act()
    monkeypatch.setattr(hostinstall, "act", fake)
    return fake


@pytest.fixture
def act_installing(monkeypatch, dpkg) -> Act:
    fake = Act(into=dpkg)
    monkeypatch.setattr(hostinstall, "act", fake)
    return fake


# --- before any probe -------------------------------------------------------------------------------------


def test_nothing_declared_is_off_and_asks_nothing(dpkg):
    # Act
    out = systempackages.ensure({}, runner=dpkg, **DEBIAN)

    # Assert
    assert out == Outcome(State.OFF)
    assert dpkg.calls == []


def test_ci_is_skipped_in_the_shared_words(dpkg):
    # Act
    out = systempackages.ensure(APT, runner=dpkg, **{**DEBIAN, "env": {"CI": "true"}})

    # Assert
    assert out == Outcome(State.SKIPPED, "CI=true: system packages are for a machine somebody develops on")
    assert dpkg.calls == []


def test_the_container_route_is_skipped(dpkg):
    # Act
    out = systempackages.ensure(APT, runner=dpkg, container=True, **DEBIAN)

    # Assert
    assert out == Outcome(State.SKIPPED, hostinstall.CONTAINER_ROUTE_SKIP)
    assert dpkg.calls == []


@pytest.mark.parametrize("system, on_path, expected", [
    ("Darwin", set(), "brew"), ("Linux", {"apt-get", "dpkg-query"}, "apt"),
    ("Linux", {"apt-get", "dpkg-query", "brew"}, "apt"), ("Linux", {"apk"}, "apk"),
    ("Linux", {"brew"}, ""), ("Linux", {"apt-get"}, ""), ("Windows", {"choco", "winget"}, "")])
def test_the_route_is_chosen_by_platform(system, on_path, expected):
    # Act / Assert
    assert systempackages.route(system, _have(*on_path)) == expected


def test_macos_with_only_apt_declared_is_skipped_in_its_own_words(dpkg):
    # Act
    out = systempackages.ensure(APT, runner=dpkg, **MACOS)

    # Assert
    assert out == Outcome(State.SKIPPED,
                          "the manifest declares no brew packages; nothing installed for this platform")
    assert dpkg.calls == []


def test_debian_with_only_brew_declared_is_skipped_in_its_own_words(dpkg):
    # Act
    out = systempackages.ensure(BREW, runner=dpkg, **DEBIAN)

    # Assert
    assert out == Outcome(State.SKIPPED,
                          "the manifest declares no apt packages; nothing installed for this platform")
    assert dpkg.calls == []


def test_windows_with_lists_declared_is_no_route_naming_them(dpkg):
    # Act
    out = systempackages.ensure({**APT, **BREW}, runner=dpkg,
                                **{**DEBIAN, "system": "Windows", "have": _have("choco")})

    # Assert
    assert out == Outcome(State.NO_ROUTE, "no package manager this gate installs through on this host; the "
                                          "manifest declares apt: libpango-1.0-0 fonts-liberation; brew: pango")
    assert dpkg.calls == []


def test_an_apk_host_is_no_route_naming_apk_add(dpkg):
    # Act
    out = systempackages.ensure({"apk": (Package("graphviz"), Package("ttf-dejavu", "2.37-r5"))}, runner=dpkg,
                                **{**DEBIAN, "have": _have("apk")})

    # Assert
    assert out.state is State.NO_ROUTE
    assert out.detail.endswith("; as root, run: apk add graphviz ttf-dejavu=2.37-r5")
    assert dpkg.calls == []


# --- the apt probe --------------------------------------------------------------------------------------


def test_every_package_present_is_present_and_runs_nothing_as_root(dpkg, act):
    # Arrange
    dpkg.installed = dict(BOTH_INSTALLED)

    # Act
    out = systempackages.ensure(APT, runner=dpkg, **DEBIAN)

    # Assert
    assert out == Outcome(State.PRESENT, "2 apt packages")
    assert act.calls == []


def test_one_package_present_is_counted_in_the_singular(dpkg, act):
    # Arrange
    dpkg.installed = {"fonts-liberation": ("installed", "1:2.1.5-3")}

    # Act
    out = systempackages.ensure({"apt": (Package("fonts-liberation"),)}, runner=dpkg, **DEBIAN)

    # Assert
    assert out == Outcome(State.PRESENT, "1 apt package")


def test_the_probe_runs_in_the_c_locale_with_a_time_limit(dpkg):
    # Arrange
    dpkg.installed = dict(BOTH_INSTALLED)

    # Act
    systempackages.ensure(APT, runner=dpkg, **DEBIAN)

    # Assert
    argv, kw = dpkg.calls[0]
    assert argv == ["dpkg-query", "-W", "-f=${Package} ${db:Status-Status} ${Version}\n",
                    "libpango-1.0-0", "fonts-liberation"]
    assert kw["env"] == {"LC_ALL": "C"}
    assert kw["timeout"] == systempackages.PROBE_TIMEOUT_S == hostinstall.VERSION_TIMEOUT_S


def test_a_package_dpkg_knows_but_has_removed_is_missing(dpkg, act):
    # Arrange
    dpkg.installed = {**BOTH_INSTALLED, "libpango-1.0-0": ("config-files", "1.0")}

    # Act
    systempackages.ensure(APT, runner=dpkg, **DEBIAN)

    # Assert
    assert act.calls[-1] == ["sudo", "apt-get", "install", "-y", "--", "libpango-1.0-0"]


def test_a_package_at_another_version_than_its_pin_is_missing(dpkg, act):
    # Arrange
    dpkg.installed = {"frr": ("installed", "10.6.0")}

    # Act
    systempackages.ensure({"apt": (Package("frr", "10.7.1-0~deb13u1"),)}, runner=dpkg, **DEBIAN)

    # Assert
    assert act.calls[-1][-1] == "frr=10.7.1-0~deb13u1"


def test_a_package_at_its_pin_is_present(dpkg, act):
    # Arrange
    dpkg.installed = {"frr": ("installed", "10.7.1-0~deb13u1")}

    # Act
    out = systempackages.ensure({"apt": (Package("frr", "10.7.1-0~deb13u1"),)}, runner=dpkg, **DEBIAN)

    # Assert
    assert out == Outcome(State.PRESENT, "1 apt package")
    assert act.calls == []


@pytest.mark.parametrize("answer, why", [
    (Result(1, "", "", timed_out=True), "dpkg-query timed out after 30 s"),
    (Result(127, "", "x", not_started="No such file"), "dpkg-query could not be started: No such file"),
    (Result(2, "", "dpkg-query: error: something\n"), "dpkg-query exited 2: dpkg-query: error: something"),
    (Result(1, "", "dpkg-query: something else\n"), "dpkg-query exited 1 without naming libpango-1.0-0"),
])
def test_a_probe_with_no_answer_is_failed_and_installs_nothing(answer, why, act):
    # Act
    out = systempackages.ensure(APT, runner=lambda argv, **kw: answer, **DEBIAN)

    # Assert
    assert out == Outcome(State.FAILED, f"could not ask dpkg-query: {why}")
    assert act.calls == []


# --- installing through apt -----------------------------------------------------------------------------


def test_a_probe_at_rc_0_without_a_row_for_a_name_is_failed_in_its_own_words(act):
    # Arrange: dpkg-query answered, so it was asked; it is the answer that does not say
    answer = Result(0, "fonts-liberation installed 1:2.1.5-3\n", "")

    # Act
    out = systempackages.ensure(APT, runner=lambda argv, **kw: answer, **DEBIAN)

    # Assert
    assert out == Outcome(State.FAILED, "dpkg-query exited 0 without a row for libpango-1.0-0, so whether it is "
                                        "installed is unknown; nothing was installed over it")
    assert act.calls == []


def test_each_missing_name_is_looked_up_literally_after_the_update_and_before_the_install(dpkg, act_installing):
    # Act
    systempackages.ensure(APT, runner=dpkg, **DEBIAN)

    # Assert
    assert [argv for argv, _ in dpkg.lookups] == [["apt-cache", "pkgnames", "--", "libpango-1.0-0"],
                                                  ["apt-cache", "pkgnames", "--", "fonts-liberation"]]
    assert all(kw["env"] == {"LC_ALL": "C"} and kw["timeout"] == systempackages.PROBE_TIMEOUT_S
               for _, kw in dpkg.lookups)
    assert act_installing.calls[0] == ["sudo", "apt-get", "update"]


def test_a_missing_name_the_archive_does_not_have_exactly_installs_nothing(monkeypatch):
    # Arrange: measured, `apt-get install -s -y -- c++` (no package `c++`) matched packages by regex; the
    # literal prefix lookup lists `c++-annotations-*` but no `c++`
    dpkg = Dpkg({"fonts-liberation": ("installed", "1:2.1.5-3")},
                archive={"c++-annotations-html", "libpango-1.0-0", "fonts-liberation"})
    fake = Act(into=dpkg)
    monkeypatch.setattr(hostinstall, "act", fake)
    declared = {"apt": (Package("c++"), Package("libpango-1.0-0"), Package("fonts-liberation"))}

    # Act
    out = systempackages.ensure(declared, runner=dpkg, **DEBIAN)

    # Assert
    assert out == Outcome(State.NO_ROUTE, "apt's archive has no package named exactly c++; apt-get would read it "
                                          "as a pattern or a virtual package and install whatever that matches, so "
                                          "nothing was installed - correct the name in system_packages.apt")
    assert fake.calls == [["sudo", "apt-get", "update"]]


def test_two_missing_names_the_archive_lacks_are_both_named(monkeypatch):
    # Arrange
    dpkg = Dpkg(archive={"libpango-1.0-0"})
    fake = Act(into=dpkg)
    monkeypatch.setattr(hostinstall, "act", fake)
    declared = {"apt": (Package("x.1"), Package("libpango-1.0-0"), Package("y++"))}

    # Act
    out = systempackages.ensure(declared, runner=dpkg, **DEBIAN)

    # Assert
    assert out.state is State.NO_ROUTE
    assert out.detail.startswith("apt's archive has no package named exactly x.1, y++; apt-get would read them ")


@pytest.mark.parametrize("answer, why", [
    (Result(1, "", "", timed_out=True), "apt-cache timed out after 30 s"),
    (Result(127, "", "x", not_started="No such file"), "apt-cache could not be started: No such file"),
    (Result(100, "", "E: The package lists or status file could not be parsed or opened.\n"),
     "apt-cache exited 100: E: The package lists or status file could not be parsed or opened."),
    (Result(1, "", ""), "apt-cache exited 1: nothing on stderr"),
])
def test_a_lookup_with_no_answer_is_could_not_ask_and_installs_nothing(monkeypatch, answer, why):
    # Arrange
    dpkg = Dpkg()
    fake = Act(into=dpkg)
    monkeypatch.setattr(hostinstall, "act", fake)

    def runner(argv, **kw):
        return answer if argv[0] == "apt-cache" else dpkg(argv, **kw)

    # Act
    out = systempackages.ensure(APT, runner=runner, **DEBIAN)

    # Assert
    assert out == Outcome(State.FAILED, f"could not ask apt-cache: {why}")
    assert fake.calls == [["sudo", "apt-get", "update"]]


def test_missing_without_root_or_sudo_is_no_route_with_the_root_command_line(dpkg, act):
    # Arrange
    dpkg.installed = {"fonts-liberation": ("installed", "1:2.1.5-3")}

    # Act
    out = systempackages.ensure(APT, runner=dpkg, **{**DEBIAN, "have": _have("apt-get", "dpkg-query")})

    # Assert
    assert out == Outcome(State.NO_ROUTE, "installing needs root or sudo, and there is no sudo on PATH; as root, "
                                          "run: apt-get update && apt-get install -y -- libpango-1.0-0")
    assert act.calls == []


def test_missing_with_sudo_runs_update_then_install_and_confirms(dpkg, act_installing):
    # Act
    out = systempackages.ensure(APT, runner=dpkg, **DEBIAN)

    # Assert
    assert act_installing.calls == [["sudo", "apt-get", "update"],
                                    ["sudo", "apt-get", "install", "-y", "--", "libpango-1.0-0", "fonts-liberation"]]
    assert out == Outcome(State.INSTALLED, "apt: libpango-1.0-0, fonts-liberation")
    assert len(dpkg.calls) == 2


def test_as_root_nothing_goes_through_sudo(dpkg, act_installing):
    # Act
    out = systempackages.ensure(APT, runner=dpkg, **{**DEBIAN, "euid": 0, "have": _have("apt-get", "dpkg-query")})

    # Assert
    assert act_installing.calls == [["apt-get", "update"],
                                    ["apt-get", "install", "-y", "--", "libpango-1.0-0", "fonts-liberation"]]
    assert out.state is State.INSTALLED


def test_a_pinned_missing_package_is_looked_up_by_its_bare_name(monkeypatch):
    """The archive lists names, never `name=version`: a pin looked up as written would be "no such package"
    on every host. The archive is given explicitly, so the fake does not echo whatever it is asked."""
    # Arrange
    dpkg = Dpkg(archive={"libpango-1.0-0", "libpango-1.0-doc"})
    fake = Act(into=dpkg)
    monkeypatch.setattr(hostinstall, "act", fake)
    pinned = {"apt": (Package("libpango-1.0-0", "1.56.3-1"),)}

    # Act
    out = systempackages.ensure(pinned, runner=dpkg, **DEBIAN)

    # Assert
    assert [argv for argv, _ in dpkg.lookups] == [["apt-cache", "pkgnames", "--", "libpango-1.0-0"]]
    assert fake.calls[-1] == ["sudo", "apt-get", "install", "-y", "--", "libpango-1.0-0=1.56.3-1"]
    assert out == Outcome(State.INSTALLED, "apt: libpango-1.0-0=1.56.3-1")


def test_a_failed_update_is_failed_and_installs_nothing(dpkg, monkeypatch):
    # Arrange
    fake = Act(fail={"sudo apt-get update": "sudo exited 1"}, into=dpkg)
    monkeypatch.setattr(hostinstall, "act", fake)

    # Act
    out = systempackages.ensure(APT, runner=dpkg, **DEBIAN)

    # Assert
    assert out == Outcome(State.FAILED, "`apt-get update`: sudo exited 1")
    assert fake.calls == [["sudo", "apt-get", "update"]]


def test_a_failed_install_is_failed_naming_the_command(dpkg, monkeypatch):
    # Arrange
    fake = Act(fail={"apt-get install -y -- libpango-1.0-0 fonts-liberation": "apt-get exited 100"}, into=dpkg)
    monkeypatch.setattr(hostinstall, "act", fake)

    # Act
    out = systempackages.ensure(APT, runner=dpkg, **{**DEBIAN, "euid": 0})

    # Assert
    assert out == Outcome(State.FAILED, "`apt-get install -y -- libpango-1.0-0 fonts-liberation`: apt-get exited 100")
    assert len(dpkg.calls) == 1


def test_an_install_that_left_a_package_absent_is_failed(dpkg, act):
    # Act
    out = systempackages.ensure(APT, runner=dpkg, **DEBIAN)

    # Assert
    assert out == Outcome(State.FAILED, "apt-get exited 0 but libpango-1.0-0, fonts-liberation are not installed")


def test_an_install_that_left_one_package_absent_says_is(dpkg, act):
    # Arrange
    dpkg.installed = {"fonts-liberation": ("installed", "1:2.1.5-3")}

    # Act
    out = systempackages.ensure(APT, runner=dpkg, **DEBIAN)

    # Assert
    assert out == Outcome(State.FAILED, "apt-get exited 0 but libpango-1.0-0 is not installed")


def test_a_second_probe_with_no_answer_is_failed(act):
    # Arrange: the first probe answers "both missing", the second times out
    answers = iter([Dpkg()(["dpkg-query", "-W", "-f", "libpango-1.0-0", "fonts-liberation"]),
                    Result(0, "libpango-1.0-0\n", ""), Result(0, "fonts-liberation\n", ""),
                    Result(1, "", "", timed_out=True)])

    # Act
    out = systempackages.ensure(APT, runner=lambda argv, **kw: next(answers), **DEBIAN)

    # Assert
    assert out == Outcome(State.FAILED, "could not ask dpkg-query: dpkg-query timed out after 30 s")
    assert len(act.calls) == 2


# --- brew -----------------------------------------------------------------------------------------------


def test_macos_brew_that_does_not_run_is_no_route_naming_the_install(monkeypatch, dpkg, act):
    # Arrange
    monkeypatch.setattr(hostinstall, "runs", lambda tool, env=None: False)

    # Act
    out = systempackages.ensure(BREW, runner=dpkg, **MACOS)

    # Assert
    assert out == Outcome(State.NO_ROUTE, "Homebrew does not run here; install Homebrew (declare `brew` in "
                                          "`toolchains:`), then run: brew install pango")
    assert dpkg.calls == [] and act.calls == []


def test_brew_that_cannot_be_asked_is_failed(monkeypatch, act):
    # Arrange
    def hangs(tool, env=None):
        raise hostinstall.NoAnswer("brew timed out after 30 s")
    monkeypatch.setattr(hostinstall, "runs", hangs)
    probe = Brew()

    # Act
    out = systempackages.ensure(BREW, runner=probe, **MACOS)

    # Assert
    assert out == Outcome(State.FAILED, "could not ask brew: brew timed out after 30 s")
    assert probe.calls == [] and act.calls == []


def test_brew_present_is_present(monkeypatch, act):
    # Arrange
    monkeypatch.setattr(hostinstall, "runs", lambda tool, env=None: True)

    # Act
    out = systempackages.ensure(BREW, runner=Brew({"pango"}), **MACOS)

    # Assert
    assert out == Outcome(State.PRESENT, "1 brew package")
    assert act.calls == []


def test_brew_missing_installs_without_sudo_and_confirms(monkeypatch):
    # Arrange
    monkeypatch.setattr(hostinstall, "runs", lambda tool, env=None: True)
    probe = Brew()
    fake = Act(into=probe)
    monkeypatch.setattr(hostinstall, "act", fake)

    # Act
    out = systempackages.ensure(BREW, runner=probe, **MACOS)

    # Assert
    argv, kw = probe.calls[0]
    assert argv == ["brew", "list", "--versions", "pango"]
    assert kw["timeout"] == systempackages.PROBE_TIMEOUT_S
    assert fake.calls == [["brew", "install", "pango"]]
    assert out == Outcome(State.INSTALLED, "brew: pango")


def test_brew_as_root_is_no_route(monkeypatch, act):
    # Arrange
    monkeypatch.setattr(hostinstall, "runs", lambda tool, env=None: True)

    # Act
    out = systempackages.ensure(BREW, runner=Brew(), **{**MACOS, "euid": 0})

    # Assert
    assert out == Outcome(State.NO_ROUTE, "Homebrew refuses to run as root; run support install as your own user "
                                          "(missing: pango)")
    assert act.calls == []


@pytest.mark.parametrize("answer, why", [
    (Result(2, "", "Error: something\n"), "brew exited 2: Error: something"),
    (Result(1, "", "", timed_out=True), "brew timed out after 30 s"),
    (Result(127, "", "x", not_started="No such file"), "brew could not be started: No such file"),
])
def test_a_brew_probe_with_no_answer_is_failed(monkeypatch, act, answer, why):
    # Arrange
    monkeypatch.setattr(hostinstall, "runs", lambda tool, env=None: True)

    # Act
    out = systempackages.ensure(BREW, runner=lambda argv, **kw: answer, **MACOS)

    # Assert
    assert out == Outcome(State.FAILED, f"could not ask brew: {why}")
    assert act.calls == []


def test_the_default_runner_is_the_kernels_run_resolved_when_called(monkeypatch, act):
    # Arrange
    import simplon.kernel.run as kernel_run
    probe = Dpkg(dict(BOTH_INSTALLED))
    monkeypatch.setattr(kernel_run, "run", probe)

    # Act
    out = systempackages.ensure(APT, **DEBIAN)

    # Assert
    assert out.state is State.PRESENT
    assert len(probe.calls) == 1


def test_a_brew_probe_at_rc_0_that_does_not_name_a_formula_is_failed(monkeypatch, act):
    # Arrange: unmeasured on a Mac; a name with no line at rc 0 is no answer, never "missing"
    monkeypatch.setattr(hostinstall, "runs", lambda tool, env=None: True)

    # Act
    out = systempackages.ensure(BREW, runner=lambda argv, **kw: Result(0, "", ""), **MACOS)

    # Assert
    assert out == Outcome(State.FAILED, "brew exited 0 without a row for pango, so whether it is installed is "
                                        "unknown; nothing was installed over it")
    assert act.calls == []
