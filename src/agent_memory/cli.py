"""User-facing command line and JSON output."""

import argparse
import json
import os
import shutil
import sys
from contextlib import nullcontext
from pathlib import Path

from . import okf
from .files import StoreError, directory, locked, read
from .projects import Registry
from .store import Store

WRITES = {"init", "project init", "add", "update", "remove", "reindex"}


def parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False, argument_default=argparse.SUPPRESS)
    common.add_argument(
        "--home",
        type=Path,
        help="memory root (default AGENT_MEMORY_HOME or ~/.agents/agent-memory)",
    )
    common.add_argument(
        "--cwd", type=Path, help="working directory for project discovery"
    )
    common.add_argument(
        "--json", action="store_true", help="emit machine-readable output"
    )
    cli = argparse.ArgumentParser(
        prog="agent-memory",
        parents=[common],
        description="Local, scoped Markdown memories",
    )
    commands = cli.add_subparsers(dest="command", required=True)
    for command, description in [
        ("init", "create missing store files"),
        ("validate", "check metadata, paths and indexes"),
        ("reindex", "rebuild generated index sections"),
        ("doctor", "check local setup"),
    ]:
        commands.add_parser(command, parents=[common], help=description)
    project = commands.add_parser(
        "project", parents=[common], help="manage project identity"
    )
    sub = project.add_subparsers(dest="operation", required=True)
    for operation in ("init", "resolve"):
        child = sub.add_parser(operation, parents=[common])
        child.add_argument("path", type=Path, nargs="?")
    bootstrap = commands.add_parser(
        "bootstrap", parents=[common], help="discover scoped indexes"
    )
    bootstrap.add_argument("--role", help="only primary receives discovery context")
    for command in ("list", "get", "add", "update", "remove"):
        child = commands.add_parser(
            command, parents=[common], help=f"{command} scoped memories"
        )
        child.add_argument("--scope", required=True, choices=("global", "project"))
        if command != "list":
            child.add_argument("id", help="lowercase memory ID without .md")
        if command in ("add", "update"):
            child.add_argument(
                "--source",
                action="append",
                help="append a source URL or description (repeatable)",
            )
            for field in ("type", "title", "description", "body"):
                child.add_argument(
                    f"--{field}",
                    required=command == "add",
                    help="use - for stdin" if field == "body" else None,
                )
    return cli


def diagnostics(home: Path) -> dict:
    codex = Path(os.environ.get("CODEX_HOME", "~/.codex")).expanduser()
    rule = codex / "AGENTS.override.md"
    if not rule.is_file() or not read(rule).strip():
        rule = codex / "AGENTS.md"
    skill = Path.home() / ".agents/skills/agent-memory/SKILL.md"
    info = {
        "home": str(home),
        "python": sys.version.split()[0],
        "git": shutil.which("git"),
        "skill_installed": skill.is_file(),
        "rule_detected": rule.is_file() and "agent-memory" in read(rule),
    }
    try:
        info["errors"] = Store(home).validate()
    except (OSError, ValueError) as exc:
        info["errors"] = [str(exc)]
    return info


def run(args: argparse.Namespace, home: Path, cwd: Path, command: str) -> dict:
    if command == "doctor":
        return diagnostics(home)
    if command == "project resolve":
        registry = Registry(home)
        project = registry.resolve(args.path or cwd)
        if not project:
            return {"project": None}
        return {
            "project": project.id,
            "path": str(registry.projects_dir / project.id),
            **project.record(),
            "registered": project.id in registry.projects,
        }
    if command == "init":
        directory(home)
    body = getattr(args, "body", None)
    if body == "-":
        body = sys.stdin.read()
    if command in WRITES and not home.exists():
        raise StoreError("missing memory store, run agent-memory init")
    with locked(home) if command in WRITES else nullcontext():
        store = Store(home)
        if command in ("init", "reindex"):
            store.initialise(reindex=command == "reindex")
            return {"home": str(home)}
        if command == "validate":
            return {"errors": store.validate()}
        if command == "project init":
            project = store.registry.resolve(args.path or cwd, register=True)
            if not project:
                raise StoreError("cannot register project")
            return {"project": project.id, "path": str(store.provision(project))}
        if command == "bootstrap":
            result, warnings = store.discover(cwd)
            for warning in warnings:
                print(f"warning: {warning}", file=sys.stderr)
            return result
        if command in ("get", "list"):
            folder, _ = store.scope(args.scope, cwd)
            if command == "list":
                return {"entries": okf.listing(folder)}
            path = okf.concept_path(folder, args.id)
            text = read(path)
            okf.parse(text)
            return {"content": text}
        fields = {
            key: vars(args)[key]
            for key in ("type", "title", "description")
            if getattr(args, key, None) is not None
        }
        path = store.mutate(
            command,
            args.scope,
            cwd,
            args.id,
            fields,
            body,
            getattr(args, "source", None) or [],
        )
        return {"path": str(path)}


def display(data: dict) -> None:
    for key, value in data.items():
        if key == "content":
            print(value, end="")
        elif key == "errors":
            if value:
                print("\n".join(value), file=sys.stderr)
            else:
                print("Store is valid.")
        elif key == "entries":
            if value:
                print("\n".join(value))
        elif isinstance(value, dict):
            print(f"{key}: {value['index']}")
            if value.get("entries"):
                print(value["entries"])
        else:
            print(f"{key}: {value}")


def main() -> int:
    args = parser().parse_args()
    command = args.command
    if command == "project":
        command += " " + args.operation
    as_json = getattr(args, "json", False)
    try:
        if command == "bootstrap" and args.role != "primary":
            data = {}
        else:
            default = os.getenv("AGENT_MEMORY_HOME") or "~/.agents/agent-memory"
            home = getattr(args, "home", Path(default)).expanduser().absolute()
            # Allow platform aliases such as macOS /tmp above the storage root.
            home = home.parent.resolve() / home.name
            cwd = getattr(args, "cwd", Path.cwd())
            data = run(args, home, cwd, command)
    except (OSError, ValueError) as exc:
        if command == "bootstrap":
            print(f"warning: {exc}", file=sys.stderr)
            data = {}
        else:
            print(f"error: {exc}", file=sys.stderr)
            if as_json:
                print(json.dumps({"error": str(exc)}))
            return 1
    if as_json:
        print(json.dumps(data, ensure_ascii=False))
    else:
        display(data)
    return int(bool(data.get("errors")))
