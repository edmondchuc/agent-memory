"""Memory operations. Writers construct updated indexes under the store lock."""

import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

from . import okf
from .files import StoreError, check, directory, read, remove, write
from .merge import digest
from .projects import Project, Registry

SCOPES = ["- [Global](global/index.md)", "- [Projects](projects/index.md)"]


class Store:
    def __init__(self, home: Path):
        self.registry = Registry(home)
        self.bundle = home / "memory"
        self.global_dir = self.bundle / "global"
        self.projects = self.bundle / "projects"

    def require_init(self) -> None:
        if not self.registry.path.exists():
            raise StoreError("missing config.json, run agent-memory init")

    def project_lines(self, extra: Project | None = None) -> list[str]:
        ids = set(self.registry.projects)
        if extra:
            ids.add(extra.id)
        return [f"- [{key}]({key}/index.md)" for key in sorted(ids)]

    def indexes(self) -> dict[Path, okf.IndexUpdate]:
        for key in self.registry.projects:
            self.registry.check_store(key)
        result = {
            self.bundle: okf.index_update(
                self.bundle, "Agent memory", SCOPES, root=True
            ),
            self.projects: okf.index_update(
                self.projects, "Projects", self.project_lines()
            ),
        }
        for folder in [
            self.global_dir,
            *(self.projects / key for key in self.registry.projects),
        ]:
            result[folder] = okf.index_update(folder, folder.name, okf.listing(folder))
        return result

    def initialise(self, *, reindex: bool = False) -> None:
        if reindex:
            self.require_init()
        check(self.projects)
        if (
            not self.registry.path.exists()
            and self.projects.is_dir()
            and any(p.is_dir() for p in self.projects.iterdir())
        ):
            raise StoreError(
                "missing config.json for existing projects, restore the registry"
            )
        plans = self.indexes()
        if not self.registry.path.exists():
            self.registry.save()
        for folder, update in plans.items():
            directory(folder)
            if reindex or update.previous is None:
                update.save()

    def provision(self, project: Project, *, confirm: bool = False) -> Path:
        self.require_init()
        self.registry.check_store(project.id, confirm=confirm)
        folder = self.projects / project.id
        index = okf.index_update(folder, project.id, okf.listing(folder))
        parent = okf.index_update(
            self.projects, "Projects", self.project_lines(project)
        )
        self.registry.remember(project)
        directory(folder)
        index.save()
        parent.save()
        return folder

    def scope(self, scope: str, cwd: Path) -> tuple[Path, Project | None]:
        self.require_init()
        if scope == "global":
            return self.global_dir, None
        project = self.registry.resolve(cwd)
        if project is None:
            raise StoreError("unregistered project, run agent-memory project init")
        self.registry.check_store(project.id)
        return self.projects / project.id, project

    def mutate(
        self,
        action: str,
        scope: str,
        cwd: Path,
        name: str,
        fields: dict[str, str],
        body: str | None,
        origins: list[str],
    ) -> Path:
        folder, project = self.scope(scope, cwd)
        path = okf.concept_path(folder, name)
        previous = None
        if action == "add":
            if path.exists():
                raise StoreError(f"memory already exists: {name}")
            content = okf.revise({}, "", fields, body, origins)
            if content is None:
                raise StoreError("empty concept")
        elif action == "update":
            if not fields and body is None and not origins:
                raise StoreError("supply a field or body to update")
            previous = read(path)
            meta, old_body = okf.parse(previous)
            content = okf.revise(meta, old_body, fields, body, origins)
            if content is None:
                return path
        elif action == "remove":
            if not path.is_file():
                raise StoreError(f"memory does not exist: {name}")
            previous = read(path)
            content = None
        else:
            raise StoreError(f"unknown mutation: {action}")
        lines = okf.listing(folder, change=(name, content))
        if project and (
            project.id not in self.registry.projects or not folder.exists()
        ):
            self.provision(project)
        index = okf.index_update(folder, folder.name, lines)
        if content is None:
            assert previous is not None
            if project:
                link = self.registry.config["projects"][project.id].get("link", {})
                exchange = link.get("exchange")
                if (
                    exchange
                    and name in exchange["after"]
                    and name not in exchange["before"]
                ):
                    # This import reached disk. A subsequent explicit removal
                    # must not look like an import that never happened.
                    exchange["before"][name] = digest(previous)
                    self.registry.save()
            remove(path, previous)
        else:
            write(path, content, expected=previous)
        index.save()
        return path

    def preview(self, folder: Path) -> dict[str, str]:
        path = folder / "index.md"
        _, entries, _ = okf.managed(read(path))
        for line in entries.splitlines():
            match = re.fullmatch(r"- \[[^\]]*\]\(([^)]+)\.md\) —(?: .*)?", line)
            if not match or not okf.concept_path(folder, match[1]).is_file():
                raise StoreError(f"invalid entry in {path}")
        return {"index": str(path), "entries": entries}

    def discover(
        self, cwd: Path, *, project_only: bool = False
    ) -> tuple[dict, list[str]]:
        self.require_init()
        result = {}
        warnings = []
        try:
            if not project_only:
                result["global"] = self.preview(self.global_dir)
        except (OSError, ValueError) as exc:
            warnings.append(str(exc))
        try:
            project = self.registry.resolve(cwd)
            if project and project.id in self.registry.projects:
                result["project"] = self.preview(self.projects / project.id)
        except (OSError, ValueError) as exc:
            warnings.append(str(exc))
        return result, warnings

    def validate(self) -> list[str]:
        self.require_init()
        errors = []
        try:
            expected = self.indexes()
        except (OSError, ValueError) as exc:
            return [str(exc)]
        for folder, update in expected.items():
            path = folder / "index.md"
            if update.previous != update.text:
                errors.append(f"missing or stale index: {path}")
        for folder in (self.bundle, self.projects):
            if folder.is_dir():
                for item in folder.iterdir():
                    check(item)
                    if item.is_dir() and item not in expected:
                        errors.append(f"unregistered directory: {item}")
        for folder in expected:
            for path in folder.glob("*.md"):
                for link in re.findall(r"\]\(([^)]+)\)", read(path)):
                    uri = urlsplit(link)
                    if uri.scheme or uri.netloc or not uri.path:
                        continue
                    target = unquote(uri.path)
                    base = self.bundle if target.startswith("/") else folder
                    candidate = base / target.lstrip("/")
                    if ".." in candidate.parts or not candidate.is_relative_to(
                        self.bundle
                    ):
                        errors.append(f"unsafe link in {path}: {link}")
                        continue
                    check(candidate)
                    if not candidate.exists():
                        errors.append(f"broken link in {path}: {link}")
        return errors
