"""si#1122 (Marco, 2026-12-12): the derived release for a `release:open-vsx` promotion whose entry names its server.

`open_vsx: { url_from: X }`: the promotion job runs only while the repository variable or secret X is set. The
`release` job's secrets check decides it, before the cut: it checks the server's token only while X is set, says
so as a `::notice::` and in the run's summary when it is not, and hands the verdict to the job's `if:` through its
outputs. So a skipped publish shows as a skipped job with a sentence, never as a green one that published.
`open_vsx: { url: }` gates nothing: its token is checked as every other secret. Without `open_vsx:` release.yml is
what it was (the generated files and test_vsix_release_wiring.py hold that).

The check's shell is RUN here, extracted from the rendered file, under bash with the outputs GitHub would hand it:
the skip and the refusal are measured on the script itself, not on its text.
"""
from __future__ import annotations

import os
import subprocess

import pytest
import yaml

from simplon.manifest import artifactsection
from simplon.tasks import cipipeline, workflowgen
from test_vsix_release_wiring import _load, _product

_FROM = "    open_vsx: { url_from: OVSX_REGISTRY_URL, token_from: ZW_OVSX_PAT }\n"
_URL = "    open_vsx: { url: 'https://vsx.example.org', token_from: ZW_OVSX_PAT }\n"


def _release(registry: str) -> dict:
    # `release open-vsx` outside the aggregate, so it is promoted (si#916); its `env: pass: [OVSX_PAT]` kept
    text = _product("check, notes, tag, gh-publish")
    if registry:
        text = text.replace("    extension: src/ext\n", "    extension: src/ext\n" + registry, 1)
    loaded = _load(text)
    data = yaml.safe_load(text)
    entry = {w.key: w for w in cipipeline.workflows(loaded, data, product="app")}["release"]
    return yaml.safe_load(workflowgen.render(entry, manifest=loaded, product="app", source="app.yaml",
                                             artifacts=artifactsection.declared(data)))


def _check(doc: dict) -> dict:
    return next(s for s in doc["jobs"]["release"]["steps"] if s.get("name", "").startswith("Check the secrets"))


def _publish_steps(doc: dict) -> list[dict]:
    return [s for s in doc["jobs"]["open-vsx"]["steps"] if "open-vsx" in str(s.get("run", ""))]


def test_url_from_gates_the_promotion_job_on_the_release_job_s_verdict():
    doc = _release(_FROM)

    job = doc["jobs"]["open-vsx"]
    assert job["if"] == "needs.release.outputs.OVSX_REGISTRY_URL == 'true'"
    assert "release" in job["needs"]
    assert doc["jobs"]["release"]["outputs"] == {
        "OVSX_REGISTRY_URL": "${{ steps.pass-secrets-check.outputs.OVSX_REGISTRY_URL }}",
        "commit": "${{ steps.commit.outputs.commit }}",   # si#1170
        "newest": "${{ steps.newest.outputs.newest }}"}   # si#1193: `gh-publish` marks the GitHub Release "Latest"
    check = _check(doc)
    assert check["id"] == "pass-secrets-check"
    assert check["env"]["HAS_OVSX_REGISTRY_URL"] == "${{ vars.OVSX_REGISTRY_URL != '' || secrets.OVSX_REGISTRY_URL != '' }}"
    assert check["env"]["SET_ZW_OVSX_PAT"] == "${{ secrets.ZW_OVSX_PAT != '' }}"


def test_url_from_reaches_the_rehearsal_and_the_real_run_and_the_token_only_the_real_run():
    doc = _release(_FROM)

    rehearsal, real = _publish_steps(doc)

    variable = "${{ vars.OVSX_REGISTRY_URL || secrets.OVSX_REGISTRY_URL }}"
    assert "--dry-run" in rehearsal["run"] and rehearsal["env"] == {"OVSX_REGISTRY_URL": variable}
    assert real["env"]["OVSX_REGISTRY_URL"] == variable
    assert real["env"]["ZW_OVSX_PAT"] == "${{ secrets.ZW_OVSX_PAT }}"
    assert "OVSX_REGISTRY_URL" not in {key[4:] for key in _check(doc)["env"] if key.startswith("SET_")}


def test_a_literal_url_gates_nothing_and_its_token_is_checked_always():
    doc = _release(_URL)

    # si#1170: the release job's outputs are then the commit it hands on, and (si#1193) whether it is the newest
    assert "if" not in doc["jobs"]["open-vsx"] and list(doc["jobs"]["release"]["outputs"]) == ["commit", "newest"]
    check = _check(doc)
    assert "id" not in check and not any(key.startswith("HAS_") for key in check["env"])
    assert '[ "$SET_ZW_OVSX_PAT" = true ] || missing="$missing ZW_OVSX_PAT"' in check["run"].splitlines()
    assert _publish_steps(doc)[1]["env"]["ZW_OVSX_PAT"] == "${{ secrets.ZW_OVSX_PAT }}"


def test_without_open_vsx_nothing_is_gated():
    doc = _release("")

    # si#1170: the release job's outputs are then the commit it hands on, and (si#1193) whether it is the newest
    assert "if" not in doc["jobs"]["open-vsx"] and list(doc["jobs"]["release"]["outputs"]) == ["commit", "newest"]
    assert "HAS_" not in str(_check(doc))


def _run(script: str, env: dict[str, str], tmp_path) -> tuple[int, str, str, str]:
    output, summary = tmp_path / "output", tmp_path / "summary"
    output.write_text("")
    summary.write_text("")
    done = subprocess.run(["bash", "-e", "-c", script], capture_output=True, text=True, timeout=30,
                          env={"PATH": os.environ["PATH"], "GITHUB_OUTPUT": str(output),
                               "GITHUB_STEP_SUMMARY": str(summary), **env})
    return done.returncode, done.stdout, output.read_text(), summary.read_text()


@pytest.mark.parametrize("token", ["false", "true"])
def test_with_the_variable_unset_the_check_says_the_job_is_skipped_and_asks_no_token(token, tmp_path):
    check = _check(_release(_FROM))

    rc, out, output, summary = _run(check["run"], {"HAS_OVSX_REGISTRY_URL": "false", "SET_OVSX_PAT": "false",
                                                   "SET_ZW_OVSX_PAT": token}, tmp_path)

    assert rc == 0, out
    assert ("::notice::OVSX_REGISTRY_URL is not set in this repository's Actions variables or secrets, so 'release "
            "open-vsx' has no registry to publish to: the job 'open-vsx' is skipped, and the secrets only it passes "
            "are not checked: OVSX_PAT, ZW_OVSX_PAT (si#1122)") in out
    assert output == "OVSX_REGISTRY_URL=false\n"
    assert out.splitlines()[-1] == "set:", "a secret that was not checked is not reported set"
    assert summary.startswith("- **open-vsx**: skipped, nothing published")


def test_with_the_variable_set_the_server_s_token_is_required(tmp_path):
    check = _check(_release(_FROM))

    rc, out, output, summary = _run(check["run"], {"HAS_OVSX_REGISTRY_URL": "true", "SET_OVSX_PAT": "true",
                                                   "SET_ZW_OVSX_PAT": "false"}, tmp_path)

    assert rc == 1
    assert "::error::not set in this repository's Actions secrets: ZW_OVSX_PAT" in out
    assert "::notice::" not in out and summary == ""
    assert output == "OVSX_REGISTRY_URL=true\n"


def test_with_the_variable_and_the_token_set_the_check_is_green_and_says_nothing_skipped(tmp_path):
    check = _check(_release(_FROM))

    rc, out, output, summary = _run(check["run"], {"HAS_OVSX_REGISTRY_URL": "true", "SET_OVSX_PAT": "true",
                                                   "SET_ZW_OVSX_PAT": "true"}, tmp_path)

    assert rc == 0 and "::notice::" not in out and summary == ""
    assert out.splitlines()[-1] == "set: OVSX_PAT ZW_OVSX_PAT"
    assert output == "OVSX_REGISTRY_URL=true\n"
