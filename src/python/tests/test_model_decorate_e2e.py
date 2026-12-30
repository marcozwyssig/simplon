"""si#940: `build:model-decorate` against a real firn, the three outcomes told apart by firn's own report.

The binary is the pinned firn image's own `/firn`, copied to where `build:model-binary` leaves a product's
(`build/firn/firn`): a static binary like the product's (firn docs/05 section 6), without Java functions. So this
holds the task's reading of `firn decorate --format=json`, not the product binary's extra functions - those
are the product's, measured by cleon-firn.

The model is firn's acceptance fixture 314 (a decorator whose node is no longer decoratable is removed), and
for the refusal one relation that decorates its own decorators, which reaches no fixpoint from firn v0.20.0
on (firn#1441). AAA throughout.
"""
import subprocess
from pathlib import Path

import pytest

from conftest import docker_is_usable
from firnrun import FIRN_IMAGE
from simplon.manifest import context as context_mod
from simplon.manifest.context import ProductContext
from simplon.tasks import firngen

needs_docker = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run firn in")

#: A firn whose decorate reaches a fixpoint and refuses a run that never settles (firn#1441, v0.20.0 on). si#940
#: ran v0.21.0, the release cleon-firn measured; firn deleted that tag with every other but v0.27.1 (2026-12-16),
#: so this is the pinned firn.
SETTLING_FIRN = FIRN_IMAGE

METAMODEL = """package demo.deco

SelectorAspect typeOf firn.core.Class extends firn.core.AbstractAspectImplementation {
  property selector typeOf firn.core.SelectorAttribute {
    subjectCardinality = 0..1
  }
}

Action typeOf firn.core.Class extends firn.core.NamedResource {
  allowRoot = true
  property special typeOf firn.core.Attribute {
    range = firn.core.BooleanLiteral
    subjectCardinality = 0..1
  }
}

ActionProperty typeOf firn.core.Class extends firn.core.Decorator {
}

Style typeOf firn.core.Class extends firn.core.NamedResource {
  allowRoot = true
  property action typeOf firn.core.Association {
    range = demo.deco.Action
    subjectCardinality = 0..N
    objectCardinality = 0..N
  }
  property actionProperty typeOf firn.core.Composition {
    aspect typeOf demo.deco.SelectorAspect {
      implements = firn.core.DecoratingRelationAspect
      selector = "self.action[special == true]"
    }
    aspect typeOf firn.core.AutoDecoratingConfigAspectImplementation {
      implements = firn.core.OwnRelation.AutoDecoratingConfigAspect
      config = firn.core.AutoDecoratingConfig.AddRemoveDecorator
    }
    range = demo.deco.ActionProperty
    subjectCardinality = 1..1
    objectCardinality = 0..1
  }
}

open typeOf demo.deco.Action {
  special = true
}

close typeOf demo.deco.Action {
  special = false
}
"""

#: One decorator for `open` (decoratable) and one for `close` (no longer): one pass removes the second.
STYLE = """package demo.deco

style typeOf demo.deco.Style {
  action = demo.deco.open, demo.deco.close
  actionProperty typeOf demo.deco.ActionProperty {
    target = demo.deco.open
  }
  actionProperty typeOf demo.deco.ActionProperty {
    target = demo.deco.close
  }
}
"""

#: Every decorator needs a decorator of its own: no round ever changes nothing.
LOOP = """package demo.deco

Deco typeOf firn.core.Class extends firn.core.Decorator {
  property deco typeOf firn.core.Composition {
    aspect typeOf demo.deco.SelectorAspect {
      implements = firn.core.DecoratingRelationAspect
      selector = "self"
    }
    aspect typeOf firn.core.AutoDecoratingConfigAspectImplementation {
      implements = firn.core.OwnRelation.AutoDecoratingConfigAspect
      config = firn.core.AutoDecoratingConfig.AddRemoveDecorator
    }
    range = demo.deco.Deco
    subjectCardinality = 0..1
    objectCardinality = 0..1
  }
}

Holder typeOf firn.core.Class extends firn.core.NamedResource {
  allowRoot = true
  property deco typeOf firn.core.Composition {
    aspect typeOf demo.deco.SelectorAspect {
      implements = firn.core.DecoratingRelationAspect
      selector = "self"
    }
    aspect typeOf firn.core.AutoDecoratingConfigAspectImplementation {
      implements = firn.core.OwnRelation.AutoDecoratingConfigAspect
      config = firn.core.AutoDecoratingConfig.AddRemoveDecorator
    }
    range = demo.deco.Deco
    subjectCardinality = 0..1
    objectCardinality = 0..1
  }
}

h typeOf demo.deco.Holder {
}
"""


class _Ctx:
    command_path = "build decorate"


def _project(root: Path, image: str, *, loop: bool = False) -> Path:
    """A firn project under `root/m`, with `image`'s own firn where `build:model-binary` leaves a product's."""
    project = root / "m"
    (project / "model").mkdir(parents=True)
    (project / "firn.toml").write_text('name  = "deco"\nmodel = ["model"]\n')
    (project / "model" / "deco.firn").write_text(METAMODEL)
    (project / "model" / "style.firn").write_text(STYLE)
    if loop:
        (project / "model" / "loop.firn").write_text(LOOP)
    binary = project / firngen.BINARY
    binary.parent.mkdir(parents=True)
    made = subprocess.run(["docker", "create", image], capture_output=True, text=True, check=True).stdout.strip()
    try:
        subprocess.run(["docker", "cp", f"{made}:/firn", str(binary)], capture_output=True, check=True)
    finally:
        subprocess.run(["docker", "rm", made], capture_output=True)
    return project


@pytest.fixture
def product(tmp_path, monkeypatch):
    (tmp_path / "sample.yaml").write_text("product: sample\nwords: 2\n")
    monkeypatch.setattr(context_mod, "_current", ProductContext("sample", tmp_path, tmp_path / "sample.yaml"))
    return tmp_path


@needs_docker
def test_check_then_write_then_nothing_against_the_real_firn(product, capsys):
    # arrange
    project = _project(product, FIRN_IMAGE)
    style = project / "model" / "style.firn"
    before = style.read_text()

    # act
    checked = firngen.decorate(_Ctx(), image=FIRN_IMAGE, cwd="m", network="none", check=True)
    said_check = capsys.readouterr().out
    unwritten = style.read_text()
    wrote = firngen.decorate(_Ctx(), image=FIRN_IMAGE, cwd="m", network="none")
    said_write = capsys.readouterr().out
    settled = firngen.decorate(_Ctx(), image=FIRN_IMAGE, cwd="m", network="none")
    said_settled = capsys.readouterr().out

    # assert
    assert (checked, wrote, settled) == (1, 0, 0)
    assert unwritten == before
    assert "would change 1 file(s), 0 added, 1 removed" in said_check and "model/style.firn" in said_check
    assert "changed 1 file(s), 0 added, 1 removed" in said_write and "model/style.firn" in said_write
    assert "target = demo.deco.close" not in style.read_text() and "target = demo.deco.open" in style.read_text()
    assert "nothing to decorate" in said_settled and "nothing to decorate" not in said_write


@needs_docker
def test_a_model_that_does_not_resolve_is_refused_against_the_real_firn(product, capsys):
    # arrange
    project = _project(product, FIRN_IMAGE)
    with (project / "model" / "style.firn").open("a") as f:
        f.write("bad typeOf demo.deco.Nope {\n}\n")

    # act
    rc = firngen.decorate(_Ctx(), image=FIRN_IMAGE, cwd="m", network="none")

    # assert
    got = capsys.readouterr()
    assert rc == 1
    assert "refused" in got.err and "E200" in got.err and "model/style.firn:" in got.err
    assert "nothing to decorate" not in got.out


@needs_docker
def test_a_run_that_never_settles_is_refused_against_the_real_firn(product, capsys):
    # arrange
    project = _project(product, SETTLING_FIRN, loop=True)
    before = (project / "model" / "loop.firn").read_text()

    # act
    rc = firngen.decorate(_Ctx(), image=SETTLING_FIRN, cwd="m", network="none")

    # assert
    got = capsys.readouterr()
    assert rc == 1
    assert "no fixpoint in 32 rounds" in got.err and "'demo.deco.Deco.deco' adds or removes" in got.err
    assert (project / "model" / "loop.firn").read_text() == before
    assert "nothing to decorate" not in got.out
