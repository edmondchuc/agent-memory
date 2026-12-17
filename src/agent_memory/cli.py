"""User-facing command line and JSON output."""

import argparse
import os
import shutil
import sys
import unicodedata
from contextlib import ExitStack
from pathlib import Path

from . import discovery, migration, okf, sync
from .files import StoreError, directory, locked, read
from .projects import Project, Registry
from .store import Store

WRITES = {
    "remote add",
    "project link",
    "sync",
    "remote migrate",
    "init",
    "project init",
    "add",
    "update",
    "remove",
    "reindex",
}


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
        description="Project memories in local Markdown files",
    )
    commands = cli.add_subparsers(dest="command", required=True)
    for command, description in [
        ("init", "create missing store files"),
        ("validate", "check metadata, paths and indexes"),
        ("reindex", "rebuild generated index sections"),
        ("doctor", "check the local runtime and memory store"),
    ]:
        commands.add_parser(command, parents=[common], help=description)
    project = commands.add_parser(
        "project", parents=[common], help="manage project identity"
    )
    sub = project.add_subparsers(dest="operation", required=True)
    for operation in ("init", "resolve"):
        child = sub.add_parser(operation, parents=[common])
        child.add_argument("path", type=Path, nargs="?")
    attach = sub.add_parser(
        "link", parents=[common], help="link and synchronise the current project"
    )
    attach.add_argument(
        "key",
        help="remote project ID. Linking publishes existing project memories immediately",
    )
    remote = commands.add_parser(
        "remote", parents=[common], help="configure a private memory repository"
    )
    remote_ops = remote.add_subparsers(dest="operation", required=True)
    remote_ops.add_parser(
        "migrate",
        parents=[common],
        help="upgrade all tracked legacy indexes after stopping old clients",
    )
    setup = remote_ops.add_parser("add", parents=[common])
    setup.add_argument("name", choices=["origin"])
    setup.add_argument("url")
    exchange = commands.add_parser(
        "sync", parents=[common], help="exchange linked project memories"
    )
    exchange.add_argument(
        "--if-linked", action="store_true", help="skip unlinked projects"
    )
    ops = exchange.add_subparsers(dest="operation")
    ops.add_parser("status", parents=[common], help="show pending local changes")
    bootstrap = commands.add_parser(
        "bootstrap", parents=[common], help="discover current project memories"
    )
    bootstrap.add_argument("--role", help="primary, cloud or scheduled task owner")
    bootstrap.add_argument(
        "--budget", type=discovery.budget, help="total discovery bytes"
    )
    for command in ("list", "audit", "get", "add", "update", "remove"):
        child = commands.add_parser(
            command, parents=[common], help=f"{command} project memories"
        )
        if command == "list":
            child.add_argument("--limit", type=int)
            child.add_argument("--offset", type=int, default=0)
            child.add_argument("--type")
            child.add_argument("--query", help="match ID, title or description")
        if command not in ("list", "audit"):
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


def resolve_home(home: Path, *, warn_permissions: bool) -> Path:
    try:
        home = home.expanduser()
    except RuntimeError as exc:
        raise StoreError(f"cannot expand memory home: {home}") from exc
    # Allow platform aliases such as macOS /tmp above the storage root.
    home = home.absolute()
    home = home.parent.resolve() / home.name
    if warn_permissions and home.is_dir() and home.stat().st_mode & 0o077:
        print(
            "warning: store permissions allow group or other access, use a private directory",
            file=sys.stderr,
        )
    return home


def diagnostics(home: Path) -> dict:
    try:
        home = resolve_home(home, warn_permissions=True)
        errors = Store(home).validate()
    except (OSError, ValueError) as exc:
        errors = [str(exc)]
    return {
        "home": str(home),
        "python": sys.version.split()[0],
        "git": shutil.which("git"),
        "errors": errors,
    }


def recheck_link(
    store: Store, project: Project, cwd: Path, *, requires_link: bool
) -> Store:
    """Revalidate the original binding and task access after waiting for a lock."""
    current = Store(store.registry.path.parent)
    before = store.registry.config
    after = current.registry.config
    if before["projects"][project.id] != after["projects"].get(
        project.id
    ) or before.get("remote") != after.get("remote"):
        raise StoreError("project link changed while waiting for the checkout")
    current.registry.task_project = project
    if requires_link:
        sync.require_task_project(current, cwd, os.getenv("AGENT_MEMORY_PROJECT"))
    else:
        current.project(cwd)
    return current


def run(args: argparse.Namespace, home: Path, cwd: Path, command: str) -> dict:
    mode = os.getenv("AGENT_MEMORY_MODE", "read-write")
    role = os.getenv("AGENT_MEMORY_ROLE", getattr(args, "role", "primary"))
    if mode not in ("read-write", "read-only", "disabled"):
        raise StoreError("invalid AGENT_MEMORY_MODE")
    eligible = role in ("primary", "cloud") or (
        role == "scheduled" and "AGENT_MEMORY_MODE" in os.environ
    )
    if command == "bootstrap" and args.role is not None and role != args.role:
        return {}
    if not eligible or mode == "disabled":
        if command == "bootstrap":
            return {}
        raise StoreError("memory access disabled for this session")
    if mode == "read-only" and command in WRITES:
        raise StoreError("memory is read-only")
    requires_link = role in ("cloud", "scheduled")
    if requires_link and command in (
        "doctor",
        "validate",
        "reindex",
        "init",
        "project init",
        "project resolve",
        "project link",
        "remote add",
        "remote migrate",
    ):
        raise StoreError("only linked project memory is available")
    if command == "doctor":
        return {**diagnostics(home), "mode": mode}
    home = resolve_home(home, warn_permissions=command == "init")
    if command == "project resolve":
        registry = Registry(home)
        project = registry.resolve(args.path or cwd)
        if not project:
            return {"project": None}
        return {
            "project": project.id,
            "path": str(registry.folder(project.id)),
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
    with ExitStack() as project_lock, ExitStack() as local:
        if command in WRITES:
            local.enter_context(locked(home))
        store = Store(home)
        if command in ("init", "reindex"):
            store.initialise(reindex=command == "reindex")
            return {"home": str(home)}
        if command == "remote add":
            return sync.configure(store, args.url)
        if command == "remote migrate":
            url = store.registry.config.get("remote")
            if not url:
                raise StoreError("configure the memory remote first")
            for key, record in store.registry.config["projects"].items():
                if "link" in record and not store.registry.native(key):
                    migration.require_ready(record["link"])
                    store.registry.check_store(key)
            local.close()
            return migration.migrate(url)
        if command == "validate":
            return {"errors": store.validate()}
        if command == "project init":
            project = store.registry.resolve(args.path or cwd, register=True)
            if not project:
                raise StoreError("cannot register project")
            return {
                "project": project.id,
                "path": str(store.provision(project, confirm=True)),
            }
        if requires_link:
            sync.require_task_project(store, cwd, os.getenv("AGENT_MEMORY_PROJECT"))
        if command == "project link":
            local.close()
            client = sync.link(home, cwd, args.key)
            return client.exchange()
        if command.startswith("sync"):
            client = sync.client(store, store.registry.resolve(cwd))
            if client is None:
                if command == "sync status" or (command == "sync" and args.if_linked):
                    return {"linked": False}
                raise StoreError("project is not linked")
            local.close()
            if command == "sync status":
                with locked(client.repo.path):
                    recheck_link(
                        store, client.project, cwd, requires_link=requires_link
                    )
                    return client.status()
            return client.exchange()
        if command == "bootstrap":
            project = store.find_project(cwd)
            if project is None or project.id not in store.registry.projects:
                return {}
        else:
            project = store.project(cwd)
        if command in ("bootstrap", "audit", "get", "list"):
            folder = store.registry.folder(project.id)
            if store.registry.native(project.id):
                project_lock.enter_context(locked(store.registry.checkout(project.id)))
                store = recheck_link(store, project, cwd, requires_link=requires_link)
            hidden = store.registry.hidden(project.id)
        if command in ("bootstrap", "audit"):
            size = getattr(args, "budget", None) or discovery.budget(
                os.getenv("AGENT_MEMORY_BUDGET", "4096")
            )
            if command == "audit":
                client = sync.client(store, project)
                return discovery.audit(
                    folder,
                    mode,
                    size,
                    hidden=hidden,
                    repo=client.repo if client else None,
                )
            if hidden:
                warning = "unresolved memories omitted: " + ", ".join(sorted(hidden))
                print(terminal(f"warning: {warning}"), file=sys.stderr)
            return discovery.bounded(store.preview(folder, hidden), size)
        if command in ("get", "list"):
            if command == "list":
                if args.offset < 0 or (args.limit is not None and args.limit < 1):
                    raise StoreError(
                        "expected a non-negative offset and positive limit"
                    )
                entries = okf.listing(
                    folder, kind=args.type, query=args.query, hidden=hidden
                )
                end = args.offset + args.limit if args.limit else None
                return {"entries": entries[args.offset : end]}
            if args.id in hidden:
                raise StoreError("memory withheld until Git conflict resolution")
            path = okf.concept_path(folder, args.id)
            text = read(path)
            okf.parse(text)
            if store.registry.native(project.id):
                okf.check_markers(text)
            return {"content": text}
        client = sync.client(store, project)
        if client:
            # Serialise the local change with its publication. Always drop
            # the home lock before waiting for an in-progress exchange.
            local.close()
            project_lock.enter_context(locked(client.repo.path))
            local.enter_context(locked(home))
            store = recheck_link(store, project, cwd, requires_link=requires_link)
            client.check()
        fields = {
            key: vars(args)[key]
            for key in ("type", "title", "description")
            if getattr(args, key, None) is not None
        }
        path = store.mutate(
            command,
            project,
            args.id,
            fields,
            body,
            getattr(args, "source", None) or [],
        )
        result = {"path": str(path)}
        if client:
            local.close()
            try:
                result.update(client.exchange_locked())
            except (ValueError, OSError) as exc:
                result.update(
                    pending=[args.id],
                    errors=[f"saved locally, publication unconfirmed: {exc}"],
                )
        return result


def terminal(text: str) -> str:
    """Keep untrusted control sequences out of human-readable output."""
    return "".join(
        ascii(ch)[1:-1]
        if ch not in "\n\t" and unicodedata.category(ch) in ("Cc", "Cf")
        else ch
        for ch in text
    )


def emit(*parts: object, end: str = "\n", file=None) -> None:
    print(terminal(" ".join(map(str, parts))), end=end, file=file)


def display(data: dict) -> None:
    for key, value in data.items():
        if key == "content":
            emit(value, end="")
        elif key == "errors":
            if value:
                emit("\n".join(value), file=sys.stderr)
            else:
                emit("Store is valid.")
        elif key == "memories":
            for note in value:
                emit(
                    f"{note['id']} ({note['type']})  modified {note['modified'] or 'unknown'}"
                )
                for source in note["sources"]:
                    emit(f"  source: {source}")
                if note["stale"]:
                    emit("  warning: expired or invalid stale_after")
        elif key == "oversized" and value:
            emit(
                "warning: index exceeds discovery budget, filter or page results",
                file=sys.stderr,
            )
        elif key == "entries":
            if value:
                emit("\n".join(value))
        elif isinstance(value, dict):
            emit(f"{key}: {value.get('index', '')}")
            if "count" in value:
                emit(value["count"], value.get("hint", ""))
            elif value.get("entries"):
                emit(value["entries"])
        else:
            emit(f"{key}: {value}")


def main() -> int:
    args = parser().parse_args()
    command = args.command
    if getattr(args, "operation", None):
        command += " " + args.operation
    as_json = getattr(args, "json", False)
    try:
        default = os.getenv("AGENT_MEMORY_HOME") or "~/.agents/agent-memory"
        home = getattr(args, "home", Path(default))
        cwd = getattr(args, "cwd", Path.cwd())
        data = run(args, home, cwd, command)
    except (OSError, ValueError) as exc:
        if command == "bootstrap":
            print(terminal(f"warning: {exc}"), file=sys.stderr)
            data = {}
        else:
            print(terminal(f"error: {exc}"), file=sys.stderr)
            if as_json:
                sys.stdout.buffer.write(discovery.json_line({"error": str(exc)}))
            return 1
    if as_json:
        sys.stdout.buffer.write(discovery.json_line(data))
    else:
        display(data)
    return int(bool(data.get("errors")))
