"""si#935: the `system_packages:` section, read once for the host gate and the image build.

Pure reading: no machine is consulted, so every refusal here is a load-time diagnosis. AAA throughout.
"""
from __future__ import annotations

import pytest

from simplon.adapters import systempackages
from simplon.adapters.systempackages import Package


def test_no_section_declares_nothing():
    # Arrange / Act / Assert
    assert systempackages.declared({}) == {}
    assert systempackages.declared({"system_packages": None}) == {}


def test_each_manager_is_read_in_order_and_an_empty_list_is_nothing():
    # Arrange
    data = {"system_packages": {"brew": ["pango"], "apt": ["libpango-1.0-0", "fonts-liberation"], "apk": []}}

    # Act
    got = systempackages.declared(data)

    # Assert
    assert list(got) == ["apt", "brew"]
    assert got["apt"] == (Package("libpango-1.0-0"), Package("fonts-liberation"))
    assert got["brew"] == (Package("pango"),)


def test_a_pinned_entry_carries_its_version():
    # Arrange
    data = {"system_packages": {"apt": ["frr=10.7.1-0~deb13u1"]}}

    # Act
    got = systempackages.declared(data)

    # Assert
    assert got["apt"] == (Package("frr", "10.7.1-0~deb13u1"),)
    assert str(got["apt"][0]) == "frr=10.7.1-0~deb13u1"
    assert str(Package("pango")) == "pango"


def test_the_same_name_under_two_managers_is_no_duplicate():
    # Arrange
    data = {"system_packages": {"apt": ["pango"], "brew": ["pango"]}}

    # Act
    got = systempackages.declared(data)

    # Assert
    assert got == {"apt": (Package("pango"),), "brew": (Package("pango"),)}


def test_build_arguments_are_one_per_declared_manager_space_joined():
    # Arrange
    declared = systempackages.declared({"system_packages": {
        "apt": ["libpango-1.0-0", "frr=10.7.1-0~deb13u1"], "brew": ["pango"]}})

    # Act
    arguments = systempackages.build_arguments(declared)

    # Assert
    assert arguments == {"SYSTEM_PACKAGES_APT": "libpango-1.0-0 frr=10.7.1-0~deb13u1",
                         "SYSTEM_PACKAGES_BREW": "pango"}


def test_nothing_declared_derives_no_build_argument():
    # Arrange / Act / Assert
    assert systempackages.build_arguments({}) == {}


@pytest.mark.parametrize("section, said", [
    ("libpango", "'system_packages:' must be a mapping of package manager to package list"),
    (["apt"], "'system_packages:' must be a mapping of package manager to package list"),
    ([], "'system_packages:' must be a mapping of package manager to package list"),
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
    # Arrange
    data = {"system_packages": section}

    # Act
    with pytest.raises(ValueError) as raised:
        systempackages.declared(data, source="biz-cockpit.yaml")

    # Assert
    assert said in str(raised.value)
    assert str(raised.value).startswith("biz-cockpit.yaml: ")


# --- what apt would read as something other than "install this name" (si#935 review, measured) ---------
# `apt-get install -s -y bash-completion-` on Debian 13.8 (2026-12-02): "The following packages will be
# REMOVED: bash-completion", rc 0. `name/release` never matches dpkg-query's row, and a `.deb` entry is a
# local file. The host gate hands these names to `sudo apt-get install -y`, so they are refused at load.

PLAIN = "lower-case letters, digits and '+', '.', '-'"


@pytest.mark.parametrize("manager, entry, said", [
    ("apt", "bash-completion-", "ends in '-', which apt reads as 'remove this package'"),
    ("apk", "graphviz-", "ends in '-', which apt reads as 'remove this package'"),
    ("apt", "bash/trixie", PLAIN),
    ("apt", "bash:amd64", PLAIN),
    ("apt", "libpango*", PLAIN),
    ("apt", "lib?ango", PLAIN),
    ("apt", "lib[p]ango", PLAIN),
    ("apt", "./x.deb", PLAIN),
    ("apt", "Bash", PLAIN),
    ("apt", "x", PLAIN),
    ("apt", "pango.deb", "ends in '.deb', which apt installs as a file from disk"),
    ("apt", "frr=-1.0", "pins version '-1.0', which is not a package version"),
    ("apt", "frr=1.0;id", "pins version '1.0;id', which is not a package version"),
    ("apk", "graphviz=2.4*", "pins version '2.4*', which is not a package version"),
    ("apt", "R", PLAIN),
    ("apt", "apr-util-dbd_mysql", PLAIN),
    ("apk", "graphviz/edge", "is not an apk package name: letters, digits and '+', '.', '_', '-'"),
    ("apk", "py3-*", "is not an apk package name: letters, digits and '+', '.', '_', '-'"),
    ("apk", "a:b", "is not an apk package name: letters, digits and '+', '.', '_', '-'"),
    ("brew", "user/tap/pango", "is not a Homebrew formula name"),
    ("brew", "Pango", "is not a Homebrew formula name"),
    ("brew", "pango*", "is not a Homebrew formula name"),
])
def test_a_name_apt_or_brew_reads_as_something_else_is_refused_with_the_way_out(manager, entry, said):
    # Arrange
    data = {"system_packages": {manager: [entry]}}

    # Act
    with pytest.raises(ValueError) as raised:
        systempackages.declared(data, source="biz-cockpit.yaml")

    # Assert
    message = str(raised.value)
    assert message.startswith(f"biz-cockpit.yaml: 'system_packages.{manager}': {entry!r} ")
    assert said in message
    assert " - " in message   # the way out follows the dash


@pytest.mark.parametrize("manager, entry", [
    ("apt", "libpango-1.0-0"), ("apt", "g++"), ("apt", "fact++"), ("apt", "libstdc++6"), ("apt", "fonts-liberation=1:2.1.5-3"),
    ("apt", "frr=10.7.1-0~deb13u1"), ("apk", "ttf-dejavu=2.37-r5"), ("apk", "py3-pillow"),
    # measured in alpine:3.20 (2026-12-02): `R`, `libDebugUtils`, `apr-util-dbd_mysql` are real apk names
    ("apk", "R"), ("apk", "libDebugUtils"), ("apk", "apr-util-dbd_mysql"), ("apk", "R=4.4.0-r0"),
    ("brew", "pango"), ("brew", "python@3.12"), ("brew", "gtk+3"), ("brew", "libxml2"), ("brew", "font_x"),
])
def test_a_plain_package_name_is_read(manager, entry):
    # Act
    got = systempackages.declared({"system_packages": {manager: [entry]}})

    # Assert
    assert str(got[manager][0]) == entry
