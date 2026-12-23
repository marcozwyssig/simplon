"""GENERATED from the classes of simplon.pipeline and simplon.manifest by `./simplon.sh build model` (si#1219).

What each class of the M2 can say of a manifest, as `simplon.manifest.deliverymodel` reads it: which key has a
property of its own, and in which shape. Do not edit: firn rewrites the whole file."""
from typing import NamedTuple


class Field(NamedTuple):
    """One property: the manifest's key, the property's name, how it is written, its range, one line or any text."""

    key: str
    name: str
    shape: str
    range: str


class Record(NamedTuple):
    """One class: whether it may be a plain value instead, the class of its `entry`, and its fields in the order
    the template writes them."""

    value: bool
    entry: str
    fields: tuple[Field, ...]


RECORDS: dict[str, Record] = {
    "simplon.manifest.ProductData": Record(True, "simplon.pipeline.Value", (
    )),
    "simplon.manifest.Assets": Record(True, "simplon.pipeline.Value", (
    )),
    "simplon.manifest.Build": Record(True, "simplon.pipeline.Value", (
        Field("targets", "targets", "texts", "firn.core.StringLiteral"),
    )),
    "simplon.manifest.Carriers": Record(True, "simplon.manifest.Carrier", (
    )),
    "simplon.manifest.Carrier": Record(True, "simplon.pipeline.Value", (
        Field("proxmox", "proxmox", "one", "simplon.manifest.CarrierProxmox"),
        Field("portainer", "portainer", "one", "simplon.manifest.CarrierPortainer"),
        Field("runner", "runner", "one", "simplon.manifest.CarrierRunner"),
    )),
    "simplon.manifest.CarrierProxmox": Record(False, "simplon.pipeline.Value", (
        Field("endpoint", "endpoint", "text", "firn.core.StringLiteral"),
        Field("token_from", "token_from", "text", "firn.core.StringLiteral"),
        Field("insecure", "insecure", "flag", "firn.core.BooleanLiteral"),
        Field("node", "node", "text", "firn.core.StringLiteral"),
        Field("kind", "kind", "text", "firn.core.StringLiteral"),
        Field("template", "template", "text", "firn.core.StringLiteral"),
        Field("storage", "storage", "text", "firn.core.StringLiteral"),
        Field("cores", "cores", "number", "firn.core.IntegerLiteral"),
        Field("memory", "memory", "number", "firn.core.IntegerLiteral"),
        Field("disk", "disk", "number", "firn.core.IntegerLiteral"),
        Field("ssh_key", "ssh_key", "text", "firn.core.StringLiteral"),
    )),
    "simplon.manifest.CarrierPortainer": Record(False, "simplon.pipeline.Value", (
        Field("url_from", "url_from", "text", "firn.core.StringLiteral"),
        Field("endpoint", "endpoint", "text", "firn.core.StringLiteral"),
        Field("insecure", "insecure", "flag", "firn.core.BooleanLiteral"),
    )),
    "simplon.manifest.CarrierRunner": Record(False, "simplon.pipeline.Value", (
        Field("repository", "repository", "text", "firn.core.StringLiteral"),
        Field("labels", "labels", "texts", "firn.core.StringLiteral"),
        Field("token_from", "token_from", "text", "firn.core.StringLiteral"),
    )),
    "simplon.manifest.Claude": Record(True, "simplon.pipeline.Value", (
        Field("marketplaces", "marketplaces", "map", "simplon.manifest.ClaudeMarketplace"),
        Field("plugins", "plugins", "texts", "firn.core.StringLiteral"),
        Field("requires", "requires", "texts", "firn.core.StringLiteral"),
        Field("exclude", "exclude", "texts", "firn.core.StringLiteral"),
        Field("auto_install", "auto_install", "flag", "firn.core.BooleanLiteral"),
    )),
    "simplon.manifest.ClaudeMarketplace": Record(False, "simplon.pipeline.Value", (
        Field("source", "source", "text", "firn.core.StringLiteral"),
        Field("repo", "repo", "text", "firn.core.StringLiteral"),
        Field("ref", "ref", "text", "firn.core.StringLiteral"),
    )),
    "simplon.manifest.Deploy": Record(True, "simplon.pipeline.Value", (
        Field("kind", "kind", "text", "firn.core.StringLiteral"),
        Field("into", "into", "text", "firn.core.StringLiteral"),
        Field("source", "source", "one", "simplon.manifest.DeploySource"),
    )),
    "simplon.manifest.DeploySource": Record(False, "simplon.pipeline.Value", (
        Field("artifacts", "artifacts", "texts", "firn.core.StringLiteral"),
    )),
    "simplon.manifest.DoctoolchainVersion": Record(True, "simplon.pipeline.Value", (
    )),
    "simplon.manifest.EnvVar": Record(True, "simplon.pipeline.Value", (
    )),
    "simplon.manifest.Generate": Record(True, "simplon.pipeline.Value", (
    )),
    "simplon.manifest.Generated": Record(True, "simplon.manifest.GeneratedEntry", (
    )),
    "simplon.manifest.GeneratedEntry": Record(True, "simplon.pipeline.Value", (
        Field("path", "path", "text", "firn.core.StringLiteral"),
        Field("by", "by", "text", "firn.core.StringLiteral"),
    )),
    "simplon.manifest.Gh": Record(True, "simplon.pipeline.Value", (
        Field("extensions", "extensions", "texts", "firn.core.StringLiteral"),
    )),
    "simplon.manifest.Instance": Record(True, "simplon.pipeline.Value", (
        Field("env_var", "env_var", "text", "firn.core.StringLiteral"),
        Field("default", "default", "text", "firn.core.StringLiteral"),
        Field("max_id_len", "max_id_len", "number", "firn.core.IntegerLiteral"),
    )),
    "simplon.manifest.LabEgress": Record(True, "simplon.pipeline.Value", (
        Field("isolation_env", "isolation_env", "text", "firn.core.StringLiteral"),
        Field("harden_env", "harden_env", "text", "firn.core.StringLiteral"),
        Field("rule_tag", "rule_tag", "text", "firn.core.StringLiteral"),
    )),
    "simplon.manifest.Layout": Record(True, "simplon.pipeline.Value", (
        Field("build_root", "build_root", "text", "firn.core.StringLiteral"),
        Field("template", "template", "text", "firn.core.StringLiteral"),
        Field("tests", "tests", "text", "firn.core.StringLiteral"),
    )),
    "simplon.manifest.Merge": Record(True, "simplon.pipeline.Value", (
    )),
    "simplon.manifest.Nexus": Record(True, "simplon.pipeline.Value", (
        Field("http_port", "http_port", "number", "firn.core.IntegerLiteral"),
        Field("proxy_repositories", "proxy_repositories", "list", "simplon.manifest.NexusRepository"),
    )),
    "simplon.manifest.NexusRepository": Record(False, "simplon.pipeline.Value", (
        Field("format", "format", "text", "firn.core.StringLiteral"),
        Field("api", "api", "text", "firn.core.StringLiteral"),
    )),
    "simplon.manifest.Node": Record(True, "simplon.pipeline.Value", (
        Field("version", "version", "text", "firn.core.StringLiteral"),
    )),
    "simplon.manifest.Output": Record(True, "simplon.pipeline.Value", (
    )),
    "simplon.manifest.Releases": Record(True, "simplon.pipeline.Value", (
        Field("from", "from", "text", "firn.core.StringLiteral"),
        Field("complete_from", "complete_from", "text", "firn.core.StringLiteral"),
        Field("page", "page", "text", "firn.core.StringLiteral"),
    )),
    "simplon.manifest.Runner": Record(True, "simplon.pipeline.Value", (
        Field("kind", "kind", "text", "firn.core.StringLiteral"),
        Field("labels", "labels", "texts", "firn.core.StringLiteral"),
        Field("python", "python", "text", "firn.core.StringLiteral"),
    )),
    "simplon.manifest.Sources": Record(True, "simplon.pipeline.Value", (
    )),
    "simplon.manifest.Suites": Record(True, "simplon.pipeline.Value", (
        Field("gates", "gates", "list", "simplon.manifest.SuiteGate"),
        Field("report", "report", "one", "simplon.manifest.SuitesReport"),
        Field("reports", "reports", "text", "firn.core.StringLiteral"),
        Field("logs", "logs", "text", "firn.core.StringLiteral"),
        Field("logs_command", "logs_command", "text", "firn.core.StringLiteral"),
    )),
    "simplon.manifest.SuiteGate": Record(False, "simplon.pipeline.Value", (
        Field("suite", "suite", "text", "firn.core.StringLiteral"),
        Field("command", "command", "text", "firn.core.StringLiteral"),
        Field("junit", "junit", "text", "firn.core.StringLiteral"),
        Field("results", "results", "text", "firn.core.StringLiteral"),
        Field("results_from", "results_from", "text", "firn.core.StringLiteral"),
        Field("args", "args", "flag", "firn.core.BooleanLiteral"),
        Field("announce", "announce", "text", "firn.core.StringLiteral"),
    )),
    "simplon.manifest.SuitesReport": Record(False, "simplon.pipeline.Value", (
        Field("merge", "merge", "flag", "firn.core.BooleanLiteral"),
    )),
    "simplon.manifest.SystemPackages": Record(True, "simplon.pipeline.Value", (
        Field("apt", "apt", "texts", "firn.core.StringLiteral"),
        Field("apk", "apk", "texts", "firn.core.StringLiteral"),
        Field("brew", "brew", "texts", "firn.core.StringLiteral"),
    )),
    "simplon.manifest.Toolchains": Record(True, "simplon.pipeline.Value", (
    )),
    "simplon.manifest.Tracker": Record(True, "simplon.pipeline.Value", (
        Field("kind", "kind", "text", "firn.core.StringLiteral"),
        Field("repo", "repo", "text", "firn.core.StringLiteral"),
        Field("title", "title", "text", "firn.core.StringLiteral"),
        Field("labels", "labels", "texts", "firn.core.StringLiteral"),
        Field("preamble", "preamble", "text", "firn.core.TextLiteral"),
    )),
    "simplon.manifest.Website": Record(True, "simplon.pipeline.Value", (
        Field("pages", "pages", "text", "firn.core.StringLiteral"),
        Field("by", "by", "text", "firn.core.StringLiteral"),
        Field("include", "include", "map", "simplon.manifest.WebsiteInclude"),
    )),
    "simplon.manifest.WebsiteInclude": Record(True, "simplon.pipeline.Value", (
    )),
    "simplon.manifest.Workflows": Record(True, "simplon.manifest.DeclaredWorkflow", (
    )),
    "simplon.manifest.DeclaredWorkflow": Record(True, "simplon.pipeline.Value", (
        Field("name", "name", "text", "firn.core.StringLiteral"),
        Field("path", "path", "text", "firn.core.StringLiteral"),
        Field("note", "note", "text", "firn.core.TextLiteral"),
        Field("exception", "exception", "text", "firn.core.TextLiteral"),
        Field("on", "on", "text", "firn.core.StringLiteral"),
        Field("runs_on", "runs_on", "text", "firn.core.StringLiteral"),
        Field("flow", "flow", "texts", "firn.core.StringLiteral"),
        Field("jobs", "jobs", "map", "simplon.manifest.DeclaredJob"),
    )),
    "simplon.manifest.DeclaredJob": Record(False, "simplon.pipeline.Value", (
        Field("runs_on", "runs_on", "text", "firn.core.StringLiteral"),
        Field("python", "python", "text", "firn.core.StringLiteral"),
        Field("checkout", "checkout", "flag", "firn.core.BooleanLiteral"),
        Field("note", "note", "text", "firn.core.StringLiteral"),
        Field("steps", "steps", "texts", "firn.core.StringLiteral"),
    )),
    "simplon.manifest.Taxonomy": Record(True, "simplon.pipeline.Value", (
    )),
    "simplon.manifest.Estates": Record(False, "simplon.pipeline.Value", (
        Field("env_var", "env_var", "text", "firn.core.StringLiteral"),
        Field("paths", "paths", "map", "simplon.manifest.EstatePath"),
    )),
    "simplon.manifest.EstatePath": Record(True, "simplon.pipeline.Value", (
    )),
    "simplon.pipeline.Value": Record(True, "simplon.pipeline.Value", (
    )),
    "simplon.pipeline.Port": Record(False, "simplon.pipeline.Value", (
        Field("accepts", "accepts", "kind", "simplon.pipeline.ArtifactKind"),
        Field("param", "param", "text", "firn.core.StringLiteral"),
        Field("verifies_against_evidence", "verifies_against_evidence", "flag", "firn.core.BooleanLiteral"),
        Field("compares_evidence", "compares_evidence", "flag", "firn.core.BooleanLiteral"),
    )),
    "simplon.pipeline.Task": Record(False, "simplon.pipeline.Value", (
        Field("impl", "body", "text", "firn.core.StringLiteral"),
        Field("input", "input", "map", "simplon.pipeline.Port"),
        Field("output", "output", "map", "simplon.pipeline.Port"),
    )),
    "simplon.pipeline.ProductTask": Record(False, "simplon.pipeline.Value", (
        Field("impl", "body", "text", "firn.core.StringLiteral"),
        Field("input", "input", "map", "simplon.pipeline.Port"),
        Field("output", "output", "map", "simplon.pipeline.Port"),
        Field("help", "help", "text", "firn.core.TextLiteral"),
        Field("passthrough_args", "passthrough_args", "flag", "firn.core.BooleanLiteral"),
        Field("params", "params", "map", "simplon.pipeline.ParamPresentation"),
        Field("unattended", "unattended", "flag", "firn.core.BooleanLiteral"),
        Field("publishes", "publishes", "flag", "firn.core.BooleanLiteral"),
        Field("token", "token", "text", "firn.core.StringLiteral"),
        Field("after_all", "after_all", "flag", "firn.core.BooleanLiteral"),
    )),
    "simplon.pipeline.ParamPresentation": Record(False, "simplon.pipeline.Value", (
        Field("help", "help", "text", "firn.core.TextLiteral"),
        Field("short", "short", "text", "firn.core.StringLiteral"),
        Field("metavar", "metavar", "text", "firn.core.StringLiteral"),
        Field("argument", "argument", "flag", "firn.core.BooleanLiteral"),
    )),
    "simplon.pipeline.Artifact": Record(False, "simplon.pipeline.Value", (
        Field("path", "path", "text", "firn.core.StringLiteral"),
        Field("kind", "kind", "kind", "simplon.pipeline.ArtifactKind"),
        Field("registry", "registry", "registry", "simplon.pipeline.Registry"),
    )),
    "simplon.pipeline.CiParam": Record(True, "simplon.pipeline.Value", (
        Field("env", "env", "text", "firn.core.StringLiteral"),
    )),
    "simplon.pipeline.CiEnv": Record(True, "simplon.pipeline.Value", (
    )),
    "simplon.pipeline.CiVariant": Record(False, "simplon.pipeline.Value", (
        Field("skip", "skip", "text", "firn.core.StringLiteral"),
        Field("cadence", "cadence", "text", "firn.core.StringLiteral"),
        Field("platforms", "platforms", "texts", "firn.core.StringLiteral"),
        Field("python", "python", "texts", "firn.core.StringLiteral"),
        Field("timeout_minutes", "timeout_minutes", "number", "firn.core.IntegerLiteral"),
        Field("emulates", "emulates", "texts", "firn.core.StringLiteral"),
        Field("params", "params", "map", "simplon.pipeline.CiParam"),
        Field("routes", "routes", "texts", "firn.core.StringLiteral"),
        Field("env", "env", "map", "simplon.pipeline.CiEnv"),
    )),
    "simplon.pipeline.CiGate": Record(False, "simplon.pipeline.Value", (
        Field("paths", "paths", "texts", "firn.core.StringLiteral"),
        Field("label", "label", "text", "firn.core.StringLiteral"),
        Field("synchronize", "synchronize", "flag", "firn.core.BooleanLiteral"),
    )),
    "simplon.pipeline.CiMatrix": Record(False, "simplon.pipeline.Value", (
        Field("gate", "gate", "one", "simplon.pipeline.CiGate"),
        Field("platforms", "platforms", "texts", "firn.core.StringLiteral"),
        Field("python", "python", "texts", "firn.core.StringLiteral"),
        Field("routes", "routes", "texts", "firn.core.StringLiteral"),
        Field("cells", "cells", "texts", "firn.core.StringLiteral"),
        Field("emulates", "emulates", "texts", "firn.core.StringLiteral"),
        Field("cadence", "cadence", "text", "firn.core.StringLiteral"),
        Field("timeout_minutes", "timeout_minutes", "number", "firn.core.IntegerLiteral"),
        Field("env", "env", "map", "simplon.pipeline.CiEnv"),
        Field("runner", "runner", "one", "simplon.pipeline.CiRunner"),
    )),
    "simplon.pipeline.CiRunner": Record(False, "simplon.pipeline.Value", (
        Field("kind", "kind", "text", "firn.core.StringLiteral"),
        Field("labels", "labels", "texts", "firn.core.StringLiteral"),
    )),
    "simplon.pipeline.CiRelease": Record(False, "simplon.pipeline.Value", (
        Field("emulates", "emulates", "texts", "firn.core.StringLiteral"),
        Field("timeout_minutes", "timeout_minutes", "number", "firn.core.IntegerLiteral"),
        Field("artifacts_timeout_minutes", "artifacts_timeout_minutes", "number", "firn.core.IntegerLiteral"),
        Field("runner", "runner", "one", "simplon.pipeline.CiRunner"),
    )),
    "simplon.pipeline.CommandEnv": Record(False, "simplon.pipeline.Value", (
        Field("pass", "pass", "texts", "firn.core.StringLiteral"),
    )),
    "simplon.pipeline.TaskCommand": Record(False, "simplon.pipeline.Value", (
        Field("help", "help", "text", "firn.core.TextLiteral"),
        Field("hidden", "hidden", "flag", "firn.core.BooleanLiteral"),
        Field("unattended", "unattended", "flag", "firn.core.BooleanLiteral"),
        Field("task", "task", "task", "simplon.pipeline.Task"),
        Field("consumes", "consumes", "artifacts", "simplon.pipeline.Artifact"),
        Field("produces", "produces", "artifacts", "simplon.pipeline.Artifact"),
        Field("consumes", "input", "ports", "simplon.pipeline.Binding"),
        Field("produces", "output", "ports", "simplon.pipeline.Binding"),
        Field("ci", "ci", "one", "simplon.pipeline.CiVariant"),
        Field("impl", "impl", "text", "firn.core.StringLiteral"),
        Field("with", "with", "map", "simplon.pipeline.Value"),
        Field("params", "params", "map", "simplon.pipeline.ParamPresentation"),
        Field("passthrough_args", "passthrough_args", "flag", "firn.core.BooleanLiteral"),
        Field("publishes", "publishes", "flag", "firn.core.BooleanLiteral"),
        Field("after_all", "after_all", "flag", "firn.core.BooleanLiteral"),
        Field("before_all", "before_all", "flag", "firn.core.BooleanLiteral"),
        Field("advisory", "advisory", "flag", "firn.core.BooleanLiteral"),
        Field("token", "token", "text", "firn.core.StringLiteral"),
        Field("env", "env", "one", "simplon.pipeline.CommandEnv"),
        Field("depends_on", "depends_on", "plan", "simplon.pipeline.Command"),
        Field("passes", "passes", "texts", "firn.core.StringLiteral"),
        Field("stop_on_failure", "stop_on_failure", "flag", "firn.core.BooleanLiteral"),
        Field("parallel", "parallel", "flag", "firn.core.BooleanLiteral"),
        Field("keep_awake", "keep_awake", "flag", "firn.core.BooleanLiteral"),
    )),
    "simplon.pipeline.TestResult": Record(False, "simplon.pipeline.Value", (
        Field("path", "path", "text", "firn.core.StringLiteral"),
        Field("kind", "kind", "kind", "simplon.pipeline.ArtifactKind"),
        Field("registry", "registry", "registry", "simplon.pipeline.Registry"),
    )),
    "simplon.pipeline.AggregateCommand": Record(False, "simplon.pipeline.Value", (
        Field("help", "help", "text", "firn.core.TextLiteral"),
        Field("hidden", "hidden", "flag", "firn.core.BooleanLiteral"),
        Field("unattended", "unattended", "flag", "firn.core.BooleanLiteral"),
        Field("depends_on", "depends_on", "plan", "simplon.pipeline.Command"),
        Field("passes", "passes", "texts", "firn.core.StringLiteral"),
        Field("stop_on_failure", "stop_on_failure", "flag", "firn.core.BooleanLiteral"),
        Field("parallel", "parallel", "flag", "firn.core.BooleanLiteral"),
        Field("keep_awake", "keep_awake", "flag", "firn.core.BooleanLiteral"),
        Field("ci", "ci", "one", "simplon.pipeline.CiMatrix"),
    )),
    "simplon.pipeline.Release": Record(False, "simplon.pipeline.Value", (
        Field("path", "path", "text", "firn.core.StringLiteral"),
        Field("kind", "kind", "kind", "simplon.pipeline.ArtifactKind"),
        Field("registry", "registry", "registry", "simplon.pipeline.Registry"),
    )),
    "simplon.pipeline.ReleaseCommand": Record(False, "simplon.pipeline.Value", (
        Field("help", "help", "text", "firn.core.TextLiteral"),
        Field("hidden", "hidden", "flag", "firn.core.BooleanLiteral"),
        Field("unattended", "unattended", "flag", "firn.core.BooleanLiteral"),
        Field("depends_on", "depends_on", "plan", "simplon.pipeline.Command"),
        Field("passes", "passes", "texts", "firn.core.StringLiteral"),
        Field("stop_on_failure", "stop_on_failure", "flag", "firn.core.BooleanLiteral"),
        Field("parallel", "parallel", "flag", "firn.core.BooleanLiteral"),
        Field("keep_awake", "keep_awake", "flag", "firn.core.BooleanLiteral"),
        Field("release", "release", "one", "simplon.pipeline.Release"),
        Field("produces", "output", "ports", "simplon.pipeline.Binding"),
        Field("ci", "ci", "one", "simplon.pipeline.CiRelease"),
    )),
    "simplon.pipeline.Environment": Record(False, "simplon.pipeline.Value", (
        Field("backend", "backend", "text", "firn.core.StringLiteral"),
        Field("description", "description", "text", "firn.core.StringLiteral"),
        Field("carrier", "carrier", "text", "firn.core.StringLiteral"),
        Field("stack", "stack", "text", "firn.core.StringLiteral"),
        Field("repository", "repository", "one", "simplon.pipeline.EnvironmentRepository"),
        Field("required", "required", "texts", "firn.core.StringLiteral"),
        Field("optional", "optional", "texts", "firn.core.StringLiteral"),
        Field("secret", "secret", "texts", "firn.core.StringLiteral"),
        Field("deploys", "deploys", "text", "firn.core.StringLiteral"),
        Field("directories", "directories", "list", "simplon.pipeline.EnvironmentDirectory"),
        Field("container", "container", "one", "simplon.pipeline.EnvironmentContainer"),
        Field("estate", "estate", "text", "firn.core.StringLiteral"),
        Field("servers", "servers", "map", "simplon.pipeline.Server"),
    )),
    "simplon.pipeline.Server": Record(False, "simplon.pipeline.Value", (
        Field("argv", "argv", "texts", "firn.core.StringLiteral"),
        Field("prepare", "prepare", "texts", "firn.core.StringLiteral"),
        Field("env", "env", "one", "simplon.pipeline.ServerEnv"),
        Field("cwd", "cwd", "text", "firn.core.StringLiteral"),
        Field("port", "port", "number", "firn.core.IntegerLiteral"),
        Field("ready", "ready", "one", "simplon.pipeline.ServerReady"),
        Field("venv", "venv", "one", "simplon.pipeline.ServerVenv"),
    )),
    "simplon.pipeline.ServerEnv": Record(False, "simplon.pipeline.Value", (
        Field("pass", "pass", "texts", "firn.core.StringLiteral"),
    )),
    "simplon.pipeline.ServerReady": Record(False, "simplon.pipeline.Value", (
        Field("http", "http", "text", "firn.core.StringLiteral"),
    )),
    "simplon.pipeline.ServerVenv": Record(False, "simplon.pipeline.Value", (
        Field("path", "path", "text", "firn.core.StringLiteral"),
        Field("requirements", "requirements", "text", "firn.core.StringLiteral"),
    )),
    "simplon.pipeline.EnvironmentContainer": Record(False, "simplon.pipeline.Value", (
        Field("name", "name", "text", "firn.core.StringLiteral"),
        Field("ports", "ports", "texts", "firn.core.StringLiteral"),
        Field("volumes", "volumes", "texts", "firn.core.StringLiteral"),
        Field("health_budget_s", "health_budget_s", "number", "firn.core.IntegerLiteral"),
    )),
    "simplon.pipeline.EnvironmentRepository": Record(False, "simplon.pipeline.Value", (
        Field("url", "url", "text", "firn.core.StringLiteral"),
        Field("ref", "ref", "text", "firn.core.StringLiteral"),
        Field("compose", "compose", "text", "firn.core.StringLiteral"),
        Field("credential_from", "credential_from", "text", "firn.core.StringLiteral"),
    )),
    "simplon.pipeline.EnvironmentDirectory": Record(False, "simplon.pipeline.Value", (
        Field("path", "path", "text", "firn.core.StringLiteral"),
    )),
}

#: The top-level sections, each a property of Product. The areas and what stands under them are not fields: a
#: manifest nests them (`ci: build:`), the model does not.
SECTIONS: tuple[Field, ...] = (
    Field("artifacts", "artifacts", "map", "simplon.pipeline.Artifact"),
    Field("assets", "assets", "one", "simplon.manifest.Assets"),
    Field("build", "build", "one", "simplon.manifest.Build"),
    Field("carriers", "carriers", "one", "simplon.manifest.Carriers"),
    Field("claude", "claude", "one", "simplon.manifest.Claude"),
    Field("deploy", "deploy", "one", "simplon.manifest.Deploy"),
    Field("doctoolchain_version", "doctoolchain_version", "one", "simplon.manifest.DoctoolchainVersion"),
    Field("env_var", "env_var", "one", "simplon.manifest.EnvVar"),
    Field("generate", "generate", "one", "simplon.manifest.Generate"),
    Field("generated", "generated", "one", "simplon.manifest.Generated"),
    Field("gh", "gh", "one", "simplon.manifest.Gh"),
    Field("instance", "instance", "one", "simplon.manifest.Instance"),
    Field("lab_egress", "lab_egress", "one", "simplon.manifest.LabEgress"),
    Field("layout", "layout", "one", "simplon.manifest.Layout"),
    Field("nexus", "nexus", "one", "simplon.manifest.Nexus"),
    Field("node", "node", "one", "simplon.manifest.Node"),
    Field("output", "output", "one", "simplon.manifest.Output"),
    Field("releases", "releases", "one", "simplon.manifest.Releases"),
    Field("runner", "runner", "one", "simplon.manifest.Runner"),
    Field("merge", "merge", "one", "simplon.manifest.Merge"),
    Field("sources", "sources", "one", "simplon.manifest.Sources"),
    Field("suites", "suites", "one", "simplon.manifest.Suites"),
    Field("system_packages", "system_packages", "one", "simplon.manifest.SystemPackages"),
    Field("tasks", "tasks", "map", "simplon.pipeline.ProductTask"),
    Field("taxonomy", "taxonomy", "one", "simplon.manifest.Taxonomy"),
    Field("toolchains", "toolchains", "one", "simplon.manifest.Toolchains"),
    Field("tracker", "tracker", "one", "simplon.manifest.Tracker"),
    Field("website", "website", "one", "simplon.manifest.Website"),
    Field("workflows", "workflows", "one", "simplon.manifest.Workflows"),
)
# Generated by firn, do not edit outside protected regions. id=[Writer:,a5553c7145776e23]
