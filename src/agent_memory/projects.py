"""Resolve checkout identities without writing to the working tree."""

import hashlib
import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import okf
from .clone import busy, conflicts
from .files import StoreError, check, read, write


def identity(path: Path) -> list[int]:
    info = path.stat()
    return [info.st_dev, info.st_ino]


@dataclass(frozen=True)
class Project:
    kind: str
    root: Path

    @property
    def id(self) -> str:
        label = self.root.parent.name if self.root.name == ".git" else self.root.name
        slug = re.sub("[^a-z0-9]+", "-", label.lower()).strip("-")[:60]
        digest = hashlib.sha256(os.fsencode(self.root)).hexdigest()
        return f"{slug or 'project'}-{digest[:16]}"

    def identity(self) -> list[int]:
        return identity(self.root)

    def record(self) -> dict:
        return {"kind": self.kind, "root": str(self.root), "identity": self.identity()}


def project_roots(cwd: Path) -> list[Path]:
    """Keep Git and directory discovery inside the same search boundary."""
    ceilings = {
        Path(entry).resolve()
        for entry in os.environ.get("GIT_CEILING_DIRECTORIES", "").split(os.pathsep)
        if os.path.isabs(entry)
    }
    roots = [cwd]
    for parent in cwd.parents:
        if parent in ceilings:
            break
        roots.append(parent)
    return roots


def git_common_dir(cwd: Path, roots: list[Path]) -> Path | None:
    for parent in roots:
        marker = parent / ".git"
        if marker.exists(follow_symlinks=False):
            break
    else:
        return None
    # Ignore an inherited checkout, for example when called from a Git hook.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    # Bind Git to the marker we found. A damaged nested checkout must never
    # fall back to its parent, even if a directory name contains os.pathsep.
    env["GIT_DIR"] = str(marker)
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
            cwd=cwd,
            env=env,
            capture_output=True,
            check=True,
            timeout=5,
        )
        common = Path(os.fsdecode(result.stdout.removesuffix(b"\n")))
        if common.is_absolute() and common.is_dir():
            return common.resolve(strict=True)
    except (OSError, subprocess.SubprocessError) as exc:
        raise StoreError(f"cannot resolve Git identity at {marker}: {exc}") from exc
    raise StoreError(f"invalid Git common directory at {marker}")


class Registry:
    def __init__(self, home: Path):
        self.task_project: Project | None = None
        self.path = home / "config.json"
        self.projects_dir = home / "memory" / "projects"
        check(self.path)
        self.config: dict = {"projects": {}}
        self._previous = read(self.path) if self.path.exists() else None
        if self._previous is not None:
            self.config = json.loads(self._previous)
        if not isinstance(self.config, dict) or not isinstance(
            self.config.get("projects"), dict
        ):
            raise StoreError("invalid config.json: expected a projects mapping")
        self.projects: dict[str, Project] = {}
        for key, record in self.config["projects"].items():
            if (
                not isinstance(record, dict)
                or record.get("kind") not in ("git", "directory")
                or not isinstance(record.get("root"), str)
            ):
                raise StoreError(f"invalid project record: {key}")
            project = Project(record["kind"], Path(record["root"]))
            if (
                not project.root.is_absolute()
                or ".." in project.root.parts
                or project.id != key
            ):
                raise StoreError(f"invalid project identity or collision: {key}")
            if "link" in record:
                self._validate_link(key, record["link"])
            self.projects[key] = project

    def _validate_link(self, key: str, link: dict) -> None:
        def revision(value: object) -> bool:
            return isinstance(value, str) and bool(
                re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", value)
            )

        def validate_hashes(hashes: object) -> None:
            if not isinstance(hashes, dict) or any(
                not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,119}", name)
                or not isinstance(value, str)
                or not re.fullmatch(r"[a-f0-9]{64}", value)
                for name, value in hashes.items()
            ):
                raise StoreError(f"invalid sync state: {key}")

        if (
            not isinstance(link, dict)
            or not isinstance(link.get("name"), str)
            or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,119}", link["name"])
            or not isinstance(self.config.get("remote"), str)
        ):
            raise StoreError(f"invalid project link: {key}")
        if "format" in link:
            if link["format"] != "git-v1" or not all(
                link.get(k) for k in ("identity", "clone", "git")
            ):
                raise StoreError(f"invalid native link: {key}")
            return
        if "revision" not in link or (
            link["revision"] is not None and not revision(link["revision"])
        ):
            raise StoreError(f"invalid legacy link: {key}")
        for field in ("base", "conflicts"):
            validate_hashes(link.get(field))
        if "exchange" in link:
            exchange = link["exchange"]
            if (
                not isinstance(exchange, dict)
                or not revision(exchange.get("revision"))
                or "fetched" not in exchange
                or (
                    exchange["fetched"] is not None
                    and not revision(exchange["fetched"])
                )
            ):
                raise StoreError(f"invalid pending exchange: {key}")
            for field in ("before", "after", "conflicts", "observed"):
                validate_hashes(exchange.get(field))

    def native(self, key: str) -> bool:
        return (
            self.config["projects"].get(key, {}).get("link", {}).get("format")
            == "git-v1"
        )

    def checkout(self, key: str) -> Path:
        return self.projects_dir / (key + ".clone")

    def folder(self, key: str) -> Path:
        if self.native(key):
            return (
                self.checkout(key)
                / "projects"
                / self.config["projects"][key]["link"]["name"]
            )
        return self.projects_dir / key

    def hidden(self, key: str) -> set[str]:
        if self.native(key):
            path = self.checkout(key)
            if busy(path):
                raise StoreError("unfinished Git operation in memory checkout")
            return conflicts(path)
        legacy = self.config["projects"].get(key, {}).get("link", {})
        if "exchange" in legacy:
            raise StoreError("recover the interrupted legacy exchange before reading")
        return set(legacy.get("conflicts", {}))

    def check_store(self, key: str, *, confirm: bool = False) -> None:
        if self.native(key):
            link = self.config["projects"][key]["link"]
            checkout = self.checkout(key)
            for field, path in (
                ("clone", checkout),
                ("git", checkout / ".git"),
                ("identity", self.folder(key)),
            ):
                check(path)
                if not path.is_dir() or identity(path) != link[field]:
                    raise StoreError(
                        "missing or replaced linked store, restore it before syncing"
                    )
        if "link" in self.config["projects"].get(key, {}):
            folder = self.folder(key)
            index = folder / "index.md"
            check(index)
            if not index.is_file():
                raise StoreError(
                    "missing linked project store, restore it before syncing"
                )

            okf.managed(read(index))
            link = self.config["projects"][key]["link"]
            if "identity" not in link:
                if not confirm:
                    raise StoreError(
                        "legacy linked store needs confirmation via project init"
                    )
                link["identity"] = identity(folder)
                self.save()
            elif link["identity"] != identity(folder):
                raise StoreError(
                    "linked project store replaced, restore the original directory"
                )

    def save(self) -> None:
        text = json.dumps(self.config, indent=2, sort_keys=True) + "\n"
        write(self.path, text, expected=self._previous)
        self._previous = text

    def resolve(self, path: Path, *, register: bool = False) -> Project | None:
        cwd = path.expanduser().resolve(strict=True)
        if not cwd.is_dir():
            raise StoreError(f"expected a directory: {cwd}")
        candidates = project_roots(cwd)
        common = git_common_dir(cwd, candidates)
        if common:
            project = Project("git", common)
        elif register:
            project = Project("directory", cwd)
        else:
            roots = {p.root: p for p in self.projects.values() if p.kind == "directory"}
            project = next((roots[p] for p in candidates if p in roots), None)
            if project is None:
                return None
        if self.task_project is not None and self.task_project != project:
            raise StoreError("project changed during task")
        known = self.projects.get(project.id)
        location = self.projects_dir / project.id
        check(location)
        if known != project and (
            known is not None or location.exists() or self.checkout(project.id).exists()
        ):
            raise StoreError(
                f"project identity collision or unregistered store: {project.id}"
            )
        if known is not None:
            record = self.config["projects"][project.id]
            if "identity" not in record:
                if not register:
                    raise StoreError(
                        "legacy project identity needs confirmation via project init"
                    )
            elif record["identity"] != project.identity():
                raise StoreError(
                    "project identity changed at a reused path, use a separate store"
                )
        return project

    def remember(self, project: Project) -> None:
        if project.id not in self.projects:
            self.config["projects"][project.id] = project.record()
            self.save()
            self.projects[project.id] = project
        elif "identity" not in self.config["projects"][project.id]:
            self.config["projects"][project.id]["identity"] = project.identity()
            self.save()
