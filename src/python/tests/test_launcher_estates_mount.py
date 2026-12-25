"""si#883: on the container route the launcher mounts the operator's estate directory into the kernel's container.

An operator's estate lives in a private repository of its own, which the kernel never fetches (si#883 a): the
operator checks it out and names the directory in the variable `cd: estates: env_var:` declares. On the venv
route the kernel reads it where it is. On the container route only the tree is mounted, and measured with the
0.60.0 kernel image before this change, `--estate` on a file that was there on the host answered "which is not
a file". The launcher now carries the variable's name and mounts the directory it names, read-only, at
`estates.ESTATES_MOUNT`, with both sides declared for `hostpath.translate`.

Driven against a fake `docker` that records its argv (the harness of `test_launch_container.py`), so the
assertions are on the line a shell really assembled.

AAA; the name states the behaviour under test.
"""
import pytest

from simplon.adapters import estates, hostpath
from simplon.tasks import launchers
from test_launch_container import _product, _run

MOUNT = estates.ESTATES_MOUNT


def _with_estates(tmp_path, env_var: str | None):
    """A scaffolded product whose manifest declares `cd: estates:` (naming `env_var`, or no variable when
    None), with its launchers re-rendered from that manifest the way `support launchers` does."""
    root = _product(tmp_path / "p")
    manifest = root / "democtl.yaml"
    named = f"    env_var: {env_var}\n" if env_var else ""
    text = manifest.read_text(encoding="utf-8")
    manifest.write_text(text.replace("cd:\n", f"cd:\n  estates:\n{named}    paths:\n      zw: zw/estate.yml\n", 1),
                        encoding="utf-8")
    launchers.write_launchers("democtl", root, launchers.launcher_orch_dir("democtl", root, None))
    return root


def test_the_launchers_carry_the_variable_the_manifest_names(tmp_path):
    # arrange / act
    root = _with_estates(tmp_path, "OPERATOR_ESTATES")

    # assert: both launchers, because neither reads YAML
    assert 'LAUNCH_ESTATES_VAR="OPERATOR_ESTATES"' in (root / "democtl.sh").read_text(encoding="utf-8")
    assert 'set "LAUNCH_ESTATES_VAR=OPERATOR_ESTATES"' in (root / "democtl.cmd").read_text(encoding="utf-8")


@pytest.mark.parametrize("env_var", ["DEMOCTL_ESTATES", "OPERATOR_ESTATES"], ids=["product-prefix", "other"])
def test_a_named_directory_is_mounted_read_only_and_the_kernel_is_told_the_container_side(tmp_path, env_var):
    # arrange: a prefixed name would cross by the product's namespace anyway, an unprefixed one would not
    # cross at all; either way the host's value must not reach the kernel, only the mount's
    root = _with_estates(tmp_path, env_var)
    operator = tmp_path / "estate-repo"
    operator.mkdir()

    # act
    done = _run(root, "support", "doctor", env={env_var: str(operator)})

    # assert
    assert done.returncode == 0, done.stderr
    last = f" {done.docker[-1]} "
    assert f" -v {operator}:{MOUNT}:ro " in last
    assert f" -e {env_var}={MOUNT} " in last
    assert f" -e {hostpath.ESTATES_MOUNT_ENV}={MOUNT} " in last
    assert f" -e {hostpath.ESTATES_HOST_ENV}={operator} " in last
    assert f" -e {env_var} " not in last


def test_a_relative_directory_is_mounted_by_its_absolute_path(tmp_path):
    # arrange: `-v` reads a source without a leading slash as a named volume
    root = _with_estates(tmp_path, "OPERATOR_ESTATES")
    (root / "ops").mkdir()

    # act
    done = _run(root, "support", "doctor", env={"OPERATOR_ESTATES": "ops"})

    # assert
    assert f"-v {root / 'ops'}:{MOUNT}:ro" in done.docker[-1]


@pytest.mark.parametrize("value", ["missing", "with:colon"])
def test_a_value_that_cannot_be_mounted_crosses_as_it_was_said_and_mounts_nothing(tmp_path, value):
    # arrange: the kernel inside refuses it by name (`estates.resolve`), so it has to see it
    root = _with_estates(tmp_path, "OPERATOR_ESTATES")
    said = str(tmp_path / value)

    # act
    done = _run(root, "support", "doctor", env={"OPERATOR_ESTATES": said})

    # assert
    last = f" {done.docker[-1]} "
    assert done.returncode == 0, done.stderr
    assert f":{MOUNT}" not in last and hostpath.ESTATES_HOST_ENV not in last
    assert " -e OPERATOR_ESTATES " in last


def test_an_unset_variable_mounts_nothing(tmp_path):
    # arrange
    root = _with_estates(tmp_path, "OPERATOR_ESTATES")

    # act
    done = _run(root, "support", "doctor", env={"OPERATOR_ESTATES": ""})

    # assert
    assert f":{MOUNT}" not in done.docker[-1]
    assert "OPERATOR_ESTATES" not in done.docker[-1]


@pytest.mark.parametrize("env_var", [None, "absent-section"], ids=["no-variable", "no-section"])
def test_a_manifest_naming_no_variable_renders_none_and_mounts_nothing(tmp_path, env_var):
    # arrange
    root = _product(tmp_path / "p") if env_var else _with_estates(tmp_path, None)
    (tmp_path / "estate-repo").mkdir()

    # act
    done = _run(root, "support", "doctor", env={"DEMOCTL_ESTATES": str(tmp_path / "estate-repo")})

    # assert: the scaffold's own launcher and one rendered from a section without `env_var:` say nothing
    assert 'LAUNCH_ESTATES_VAR=""' in (root / "democtl.sh").read_text(encoding="utf-8")
    assert f":{MOUNT}" not in done.docker[-1]


@pytest.mark.parametrize("value", ["-P", "-L", "-"])
def test_a_value_cd_would_read_as_an_option_is_a_directory_under_the_root(tmp_path, value):
    # arrange: unprefixed, `cd -P` went to $HOME and `cd -` to the caller's directory (si#883 review)
    root = _with_estates(tmp_path, "OPERATOR_ESTATES")
    (root / value).mkdir()

    # act
    done = _run(root, "support", "doctor", env={"OPERATOR_ESTATES": value})

    # assert
    assert done.returncode == 0, done.stderr
    assert f" -v {root / value}:{MOUNT}:ro " in f" {done.docker[-1]} "


def test_a_relative_value_is_not_searched_for_on_cdpath(tmp_path):
    # arrange: a directory of the same name elsewhere, on CDPATH, and none under the root
    root = _with_estates(tmp_path, "OPERATOR_ESTATES")
    decoy = tmp_path / "decoy"
    (decoy / "ops").mkdir(parents=True)

    # act
    done = _run(root, "support", "doctor", env={"OPERATOR_ESTATES": "ops", "CDPATH": str(decoy)})

    # assert: nothing to mount under the root, so nothing mounted, and the decoy least of all
    last = done.docker[-1]
    assert str(decoy) not in last and f":{MOUNT}" not in last


def test_the_cache_roots_are_not_searched_for_on_cdpath(tmp_path):
    # arrange: the two cache blocks predate si#883 and used the same bare `cd`
    root = _product(tmp_path / "p")
    decoy = tmp_path / "decoy"
    (decoy / "dist").mkdir(parents=True)
    (decoy / "dirs").mkdir(parents=True)

    # act: relative cache roots, run from the root, with a decoy of the same names on CDPATH
    done = _run(root, "support", "doctor",
                env={"DELIVERY_DIST_CACHE": "dist", "DELIVERY_DIR_CACHE": "dirs", "CDPATH": str(decoy)})

    # assert
    last = done.docker[-1]
    assert str(decoy) not in last
    assert f"-v {root / 'dist'}:/cache/dist" in last and f"-v {root / 'dirs'}:/cache/dirs" in last


@pytest.mark.parametrize("value", ["-", "-P"])
def test_a_cache_root_cd_would_read_as_an_option_is_a_directory_under_the_root(tmp_path, value):
    # arrange: `cd -- -` is still OLDPWD, so a relative cache root takes the `./` the estates line takes
    root = _product(tmp_path / "p")

    # act
    done = _run(root, "support", "doctor", env={"DELIVERY_DIST_CACHE": value, "DELIVERY_DIR_CACHE": value})

    # assert
    last = f" {done.docker[-1]} "
    assert done.returncode == 0, done.stderr
    assert f" -v {root / value}:/cache/dist " in last and f" -v {root / value}:/cache/dirs " in last


def test_the_estate_a_host_names_crosses_to_the_kernel(tmp_path):
    """si#1224: the kernel takes the environment's `estate:` when the run names none, so an explicit
    estate the launcher dropped would not be refused as missing any more - it would be replaced by the
    environment's estate, silently, and its contradiction check would never see it. `DELIVERY_ESTATE`
    crosses by the kernel's namespace, so a launcher rendered before si#1224 forwards it too."""
    # arrange
    root = _with_estates(tmp_path, None)

    # act
    done = _run(root, "support", "doctor", env={estates.ESTATE_ENV: "zw"})

    # assert: by name, so the value is on no command line
    assert done.returncode == 0, done.stderr
    assert f" -e {estates.ESTATE_ENV} " in f" {done.docker[-1]} "


@pytest.mark.parametrize("route", ["container", "venv", "auto"])
@pytest.mark.parametrize("retired, current", [(estates.RETIRED_ESTATE_ENV, estates.ESTATE_ENV),
                                              (estates.RETIRED_ESTATE_FILE_ENV, estates.ESTATE_FILE_ENV)],
                         ids=["name", "file"])
def test_a_retired_estate_variable_is_refused_by_the_launcher_on_every_route(tmp_path, route, retired, current):
    """si#1224 review: on the container route the launcher forwards neither retired name (they are not
    `DELIVERY_*`), so the kernel's refusal never heard them and the run went on as if nothing was said. The
    launcher refuses them itself, before it picks a route, so every route answers alike."""
    # arrange
    root = _product(tmp_path / "p")

    # act
    done = _run(root, "support", "doctor", env={retired: "lab", "DELIVERY_ROUTE": route})

    # assert: refused, naming the replacement, and nothing started
    assert done.returncode == 1, done.stdout + done.stderr
    assert f"{retired} is retired (si#1224)" in done.stderr and current in done.stderr
    assert done.docker == []


def test_the_batch_launcher_refuses_the_retired_estate_variables_too(tmp_path):
    # arrange / act: cmd.exe is not on this host, so the rendered text is what can be held
    root = _product(tmp_path / "p")
    text = (root / "democtl.cmd").read_text(encoding="utf-8")

    # assert
    for retired, current in ((estates.RETIRED_ESTATE_ENV, estates.ESTATE_ENV),
                             (estates.RETIRED_ESTATE_FILE_ENV, estates.ESTATE_FILE_ENV)):
        assert f"if defined {retired} (" in text and f"{retired} is retired ^(si#1224^)" in text and current in text
