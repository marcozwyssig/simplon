"""The `servers:` block of `deploy:dev-servers` (si#921): a pure parser, so a malformed entry is a diagnosis
naming the server and the key before anything starts."""
from __future__ import annotations

import pytest

from simplon.tasks import devservers
from simplon.tasks.devservers import Server

WHERE = "deploy dev"


def test_two_servers_parse_in_manifest_order() -> None:
    got = devservers.parse_servers({
        "backend": {"argv": ["uv", "run", "uvicorn", "app:app"], "cwd": "backend", "port": 8000},
        "frontend": {"argv": ["npm", "run", "dev"], "port": 3000},
    }, WHERE)
    assert [s.name for s in got] == ["backend", "frontend"]
    assert got[0] == Server(name="backend", argv=("uv", "run", "uvicorn", "app:app"), cwd="backend",
                            port=8000, env={}, passed=(), prepare=())
    assert got[1].argv == ("npm", "run", "dev")
    assert got[1].cwd == "."
    assert [s.port for s in got] == [8000, 3000]


def test_prepare_and_env_are_read() -> None:
    (got,) = devservers.parse_servers({"web": {
        "argv": ["npm", "run", "dev"], "prepare": ["npm", "ci"],
        "env": {"DYLD_FALLBACK_LIBRARY_PATH": "/opt/homebrew/lib", "N": 1}}}, WHERE)
    assert got.prepare == ("npm", "ci")
    assert got.env == {"DYLD_FALLBACK_LIBRARY_PATH": "/opt/homebrew/lib", "N": "1"}
    assert got.port is None


def test_env_pass_through_matches_toolchain_run() -> None:
    # toolchain:run: `env:` is a mapping NAME -> value (str() of it), and names passed from the caller are
    # `env: { pass: [NAME, ...] }` (launcherenv.of_command), by name, in the order written, once each.
    (got,) = devservers.parse_servers({"web": {
        "argv": ["x"], "env": {"A": "1", "pass": ["TOKEN", "OTHER", "TOKEN"]}}}, WHERE)
    assert got.env == {"A": "1"}
    assert got.passed == ("TOKEN", "OTHER")


@pytest.mark.parametrize("raw, fragment", [
    ({}, "at least one server"), ([], "mapping"), ({"b": {}}, "b: `argv`"),
    ({"b": {"argv": "uv run"}}, "b: `argv`"), ({"b": {"argv": []}}, "b: `argv`"),
    ({"b": {"argv": ["x"], "port": "8000"}}, "b: `port`"),
    ({"b": {"argv": ["x"], "port": True}}, "b: `port`"),
    ({"b": {"argv": ["x"], "port": 70000}}, "b: `port`"),
    ({"b": {"argv": ["x"], "port": 0}}, "b: `port`"),
    ({"b": {"argv": ["x"], "cwd": "/abs"}}, "b: `cwd`"), ({"b": {"argv": ["x"], "cwd": "../out"}}, "b: `cwd`"),
    ({"b": {"argv": ["x"], "prepare": "npm ci"}}, "b: `prepare`"),
    ({"b": {"argv": ["x"], "colour": 1}}, "b: unknown key `colour`"),
    ({"b": "x"}, "b:"),
    ({"b": {"argv": ["x"], "env": ["A"]}}, "b: `env`"),
    ({"b": {"argv": ["x"], "env": {"A": None}}}, "b: `env`"),
    ({"b": {"argv": ["x"], "env": {"pass": "TOKEN"}}}, "b: `env`"),
    ({"b": {"argv": ["x", 1]}}, "b: `argv`"), ({"b": {"argv": [""]}}, "b: `argv`"),
    ({"b": {"argv": ["x"], "cwd": "  "}}, "b: `cwd`"), ({"b": {"argv": ["x"], "cwd": "a\\b"}}, "b: `cwd`"),
    ({"b": {"argv": ["x"], "cwd": "a/../.."}}, "b: `cwd`"),
    ({"b": {"argv": ["x"], "env": {"T": "1", "pass": ["T"]}}}, "b: `env`"),
    ({"b": {"argv": ["x"], "env": {"pass": ["not a name"]}}}, "b: `env`"),
    ({"a": {"argv": ["x"], "port": 1}, "b": {"argv": ["y"], "port": 1}}, "port 1"),
])
def test_a_malformed_block_names_server_and_key(raw: object, fragment: str) -> None:
    with pytest.raises(ValueError) as caught:
        devservers.parse_servers(raw, WHERE)
    assert str(caught.value).startswith(WHERE)
    assert fragment in str(caught.value)


def test_empty_words_after_argv0_are_allowed_and_prepare_may_be_empty() -> None:
    (got,) = devservers.parse_servers({"b": {"argv": ["cmd", "--opt", ""], "prepare": []}}, WHERE)
    assert got.argv == ("cmd", "--opt", "")
    assert got.prepare == ()


@pytest.mark.parametrize("cwd, want", [("a/./b", "a/b"), ("a//b", "a/b"), ("a/../b", "b"), ("./a/", "a")])
def test_cwd_is_returned_normalised(cwd: str, want: str) -> None:
    (got,) = devservers.parse_servers({"b": {"argv": ["x"], "cwd": cwd}}, WHERE)
    assert got.cwd == want
