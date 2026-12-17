"""Project bindings and the lifecycle of persistent memory checkouts."""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from . import okf
from .clone import Clone, busy, conflicts, validate_tree
from .files import StoreError, directory, locked, read, write
from .git import Rejected, location, project_key
from .projects import Project, Registry, identity
from .store import Store


def configure(store: Store, url: str) -> dict:
    store.require_init()
    registry = store.registry
    url = location(url)
    if registry.config.get("remote", url) != url:
        raise StoreError("a different memory remote is already configured")
    registry.config["remote"] = url
    registry.save()
    return {"remote": "origin"}


def binding(store: Store, project: Project) -> dict | None:
    record = store.registry.config["projects"].get(project.id, {})
    return record.get("link")


def require_task_project(store: Store, cwd: Path, selected: str | None) -> None:
    _, project = store.scope("project", cwd)
    state = binding(store, project) if project else None
    if state is None:
        raise StoreError("cloud or scheduled task requires a linked project")
    if selected is None:
        keys = {
            record["link"]["name"]
            for record in store.registry.config["projects"].values()
            if "link" in record
        }
        if len(keys) != 1:
            raise StoreError(
                "set AGENT_MEMORY_PROJECT when several projects are linked"
            )
    elif state["name"] != selected:
        raise StoreError("project outside configured task scope")
    store.registry.task_project = project


def prepare(
    repo: Clone, existing: dict | None, notes: dict[str, str], index: str
) -> None:
    """Base legacy edits on the last confirmed commit, never today's tip."""
    repo.create()
    tip = repo.fetch()
    revision = existing["revision"] if existing else None
    if revision:
        if not tip or not repo.ancestor(revision, tip):
            raise StoreError("missing legacy project history")
        validate_tree(repo, revision, legacy=True)
        repo.git("checkout", "--quiet", "-B", "main", revision)
        original = okf.concepts(repo.folder)
        hashes = {
            name: sha256(body.encode()).hexdigest() for name, body in original.items()
        }
        if not existing or hashes != existing["base"]:
            raise StoreError("legacy baseline does not match Git history")
        for name in original.keys() - notes.keys():
            okf.concept_path(repo.folder, name).unlink()
    elif tip and not notes:
        repo.git("checkout", "--quiet", "-B", "main", tip)
    # An unlinked store has no common baseline. Start a local root commit
    # for its notes so a same-ID creation is a Git add/add conflict.
    directory(repo.folder)
    for name, text in notes.items():
        path = okf.concept_path(repo.folder, name)
        write(path, text, expected=read(path) if path.exists() else None)
    repo.commit(initial=not revision and (not tip or bool(notes)))
    if revision and tip:
        # While the legacy tree is checked out Git still tracks index.md.
        # Integrate the coordinated removal before placing the local index.
        try:
            repo.integrate(tip)
        except StoreError as exc:
            raise StoreError(
                "legacy edits could not be rebased. Review the original store against main before retrying the upgrade"
            ) from exc
        directory(repo.folder)
    text = okf.build_index(index, repo.key, okf.listing(repo.folder))
    write(repo.folder / "index.md", text, expected=None)


def link(home: Path, cwd: Path, key: str) -> None:
    project_key(key)
    with locked(home):
        store = Store(home)
        store.require_init()
        url = store.registry.config.get("remote")
        if not url:
            raise StoreError("configure the memory remote first")
        folder, project = store.scope("project", cwd)
        if not project:
            raise StoreError("no project to link")
        existing = binding(store, project)
        if existing:
            if existing["name"] != key:
                raise StoreError("project is already linked to a different remote ID")
            if store.registry.native(project.id):
                return
            if (
                "exchange" in existing
                or existing["conflicts"]
                or (not existing["revision"] and existing["base"])
            ):
                raise StoreError(
                    "finish recovery and resolve conflicts with the previous CLI before migrating"
                )
        store.provision(project)
        notes = okf.concepts(folder)
        index = read(folder / "index.md")
        destination = store.registry.checkout(project.id)
        source_identity = identity(folder)
    with TemporaryDirectory(dir=home) as temp:
        repo = Clone(Path(temp), url, key)
        prepare(repo, existing, notes, index)
        with locked(home):
            current = Store(home)
            if (
                current.registry.resolve(cwd) != project
                or binding(current, project) != existing
                or current.registry.config.get("remote") != url
                or identity(folder) != source_identity
                or okf.concepts(folder) != notes
                or read(folder / "index.md") != index
            ):
                raise StoreError("project changed while linking, retry after review")
            if destination.exists(follow_symlinks=False):
                raise StoreError("existing memory clone, inspect it before linking")
            current.registry.config["projects"][project.id]["link"] = {
                "format": "git-v1",
                "name": key,
                "identity": identity(repo.folder),
                "clone": identity(repo.path),
                "git": identity(repo.path / ".git"),
            }
            parent = okf.index_update(
                current.projects, "Projects", current.project_lines()
            )
            repo.path.rename(destination)
            try:
                current.registry.save()
            except ValueError, OSError:
                destination.rename(repo.path)
                raise
            parent.save()


class Sync:
    def __init__(self, store: Store, project: Project, state: dict):
        self.project = project
        self.home = store.registry.path.parent
        self.state = state
        if not store.registry.native(project.id):
            raise StoreError(
                "legacy memory link, upgrade with project link " + state["name"]
            )
        store.registry.check_store(project.id)
        self.repo = Clone(
            store.registry.checkout(project.id),
            store.registry.config["remote"],
            state["name"],
        )
        self.folder = self.repo.folder
        self.key = self.repo.key
        self.url = self.repo.url

    def check(self) -> None:
        registry = Registry(self.home)
        record = registry.config["projects"].get(self.project.id, {})
        if (
            record.get("link") != self.state
            or registry.config.get("remote") != self.url
            or self.project.identity() != record.get("identity")
        ):
            raise StoreError("project link changed during sync")
        registry.check_store(self.project.id)
        self.repo.verify_checkout()

    def status(self) -> dict:
        repo = self.repo
        interrupted = busy(repo.path)
        hidden = conflicts(repo.path)
        if interrupted:
            hidden.update(
                repo.ids(
                    set(
                        repo.git("diff", "--name-only", "-z", "--diff-filter=U").split(
                            "\0"
                        )
                    )
                    - {""}
                )
            )
        return {
            "linked": self.key,
            "checkout": str(repo.path),
            "revision": repo.upstream(),
            "pending": sorted(repo.pending()) if not interrupted else [],
            "conflicts": sorted(hidden),
            "recovery_pending": interrupted or bool(hidden),
        }

    def exchange(self) -> dict:
        with locked(self.repo.path):
            return self.exchange_locked()

    def exchange_locked(self) -> dict:
        self.check()
        repo = self.repo
        repo.pending()
        repo.commit()
        for attempt in range(3):
            tip = repo.fetch()
            self.check()
            if repo.dirty():
                raise StoreError("local files changed during sync, retry after review")
            if tip:
                repo.integrate(tip)
            self.check()
            try:
                repo.publish()
            except Rejected:
                if attempt == 2:
                    raise
            else:
                okf.index_update(self.folder, self.key, okf.listing(self.folder)).save()
                return self.status()
        raise StoreError("sync retry limit reached")


def client(store: Store, cwd: Path) -> Sync | None:
    project = store.registry.resolve(cwd)
    if not project:
        return None
    state = binding(store, project)
    return Sync(store, project, state) if state is not None else None
