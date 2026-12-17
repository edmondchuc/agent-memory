"""Memory operations. Writers construct updated indexes under the store lock."""

import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

from . import okf
from .files import StoreError, check, directory, read, remove, write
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
        return [
            f"- [{key}]({self.registry.folder(key).relative_to(self.projects)}/index.md)"
            for key in sorted(ids)
        ]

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
        result[self.global_dir] = okf.index_update(
            self.global_dir, "global", okf.listing(self.global_dir)
        )
        for key in self.registry.projects:
            folder = self.registry.folder(key)
            result[folder] = okf.index_update(
                folder,
                folder.name,
                okf.listing(folder, hidden=self.registry.hidden(key)),
            )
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
        folder = self.registry.folder(project.id)
        index = okf.index_update(
            folder,
            folder.name,
            okf.listing(folder, hidden=self.registry.hidden(project.id)),
        )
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
        return self.registry.folder(project.id), project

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
        linked = project is not None and self.registry.native(project.id)
        if project and self.registry.hidden(project.id):
            raise StoreError(
                "resolve outstanding memory conflicts with Git before editing"
            )
        path = okf.concept_path(folder, name)
        previous = None
        if action == "add":
            if path.exists():
                raise StoreError(f"memory already exists: {name}")
            content = okf.revise({}, "", fields, body, origins, linked=linked)
            if content is None:
                raise StoreError("empty concept")
        elif action == "update":
            if not fields and body is None and not origins:
                raise StoreError("supply a field or body to update")
            previous = read(path)
            meta, old_body = okf.parse(previous)
            content = okf.revise(meta, old_body, fields, body, origins, linked=linked)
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
            remove(path, previous)
        else:
            write(path, content, expected=previous)
        index.save()
        return path

    def preview(self, folder: Path, hidden: set[str] | None = None) -> dict[str, str]:
        path = folder / "index.md"
        _, entries, _ = okf.managed(read(path))
        visible = []
        for line in entries.splitlines():
            match = re.fullmatch(r"- \[[^\]]*\]\(([^)]+)\.md\) —(?: .*)?", line)
            if match and hidden and match[1] in hidden:
                continue
            if not match or not okf.concept_path(folder, match[1]).is_file():
                raise StoreError(f"invalid entry in {path}")
            visible.append(line)
        result = {"entries": "\n".join(visible)}
        if not hidden:
            result["index"] = str(path)
        return result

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
                self.registry.check_store(project.id)
                hidden = self.registry.hidden(project.id)
                if hidden:
                    warnings.append(
                        "unresolved memories omitted: " + ", ".join(sorted(hidden))
                    )
                result["project"] = self.preview(
                    self.registry.folder(project.id), hidden
                )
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
        allowed = set(expected)
        for key in self.registry.projects:
            if self.registry.native(key):
                allowed.update((self.projects / key, self.registry.checkout(key)))
        for folder in (self.bundle, self.projects):
            if folder.is_dir():
                for item in folder.iterdir():
                    check(item)
                    if item.is_dir() and item not in allowed:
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
