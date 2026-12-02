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
