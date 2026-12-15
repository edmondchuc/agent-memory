"""Project-only sync. The registry stores hashes and remote settings, never bodies."""

from pathlib import Path
from tempfile import TemporaryDirectory

from . import okf
from .files import StoreError, read, write
from .merge import Snapshot, digest, fingerprints, reconcile
from .projects import Project
from .remote import Rejected, Remote, location, project_key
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


def link(store: Store, cwd: Path, key: str) -> None:
    store.require_init()
    project_key(key)
    if not store.registry.config.get("remote"):
        raise StoreError("configure the memory remote first")
    _, project = store.scope("project", cwd)
    if not project:
        raise StoreError("no project to link")
    existing = binding(store, project)
    if existing is not None:
        if existing["name"] != key:
            raise StoreError("project is already linked to a different remote ID")
        return
    store.provision(project)
    store.registry.config["projects"][project.id]["link"] = {
        "name": key,
        "base": {},
        "conflicts": {},
        "revision": None,
    }
    store.registry.save()


class Sync:
    def __init__(self, store: Store, project: Project, state: dict):
        self.store = store
        self.folder = store.projects / project.id
        self.state = state
        url = store.registry.config.get("remote")
        if not isinstance(url, str) or not url:
            raise StoreError("missing memory remote")
        self.url = url
        self.key = project_key(state["name"])
        store.registry.check_store(project.id)

    def status(self) -> dict:
        base = self.state["base"]
        current = fingerprints(okf.concepts(self.folder))
        pending = sorted(
            k for k in current.keys() | base.keys() if base.get(k) != current.get(k)
        )
        return {
            "linked": self.key,
            "revision": self.state["revision"],
            "pending": pending,
            "conflicts": sorted(self.state["conflicts"]),
        }

    def show(self, name: str) -> dict:
        okf.concept_path(self.folder, name)
        with TemporaryDirectory() as temp:
            remote = Remote(Path(temp), self.url, self.key)
            if name not in remote.notes:
                raise StoreError("remote concept not found")
            return {"content": remote.notes[name]}

    def exchange(self, resolve: str | None = None, take: str | None = None) -> dict:
        """Replay against the new tip on contention, never force-push."""
        original = okf.concepts(self.folder)
        okf.lines_for(original)
        for attempt in range(3):
            try:
                with TemporaryDirectory() as temp:
                    remote = Remote(Path(temp), self.url, self.key)
                    return self._attempt(original, remote, resolve, take)
            except Rejected:
                if attempt == 2:
                    raise
        raise StoreError("sync retry limit reached")

    def _attempt(
        self, original: Snapshot, remote: Remote, resolve: str | None, take: str | None
    ) -> dict:
        base = self.state["base"].copy()
        if self.state["revision"] and (
            not remote.parent or self.key not in remote.projects
        ):
            raise StoreError("remote history missing, refusing to replace local memory")
        if resolve is not None:
            conflicts = self.state["conflicts"]
            if resolve not in conflicts or take not in ("local", "remote"):
                raise StoreError("no matching conflict")
            if digest(remote.notes.get(resolve)) != conflicts[resolve]:
                raise StoreError(
                    "remote changed again, sync and review before resolving"
                )
            # Mark the discarded side as unchanged for this one reconciliation.
            base[resolve] = digest(
                (remote.notes if take == "local" else original).get(resolve)
            )
        # Even two concurrent creations acquire a shared history once the
        # conflict is observed. A later deletion of either side must stick.
        for name, remote_hash in self.state["conflicts"].items():
            if name not in base and (name not in original or name not in remote.notes):
                base[name] = remote_hash
        plan = reconcile(base, original, remote.notes)
        index = okf.index_text(self.folder, self.folder.name, okf.lines_for(plan.local))
        path = self.folder / "index.md"
        previous_index = read(path) if path.exists() else None
        revision = remote.publish(plan.remote)
        if original != okf.concepts(self.folder):
            raise StoreError("local files changed during sync, retry after review")
        for name, text in plan.local.items():
            if original.get(name) != text:
                write(okf.concept_path(self.folder, name), text)
        for name in original.keys() - plan.local.keys():
            okf.concept_path(self.folder, name).unlink()
        if previous_index != (read(path) if path.exists() else None):
            index = okf.index_text(
                self.folder, self.folder.name, okf.lines_for(plan.local)
            )
        if not path.exists() or read(path) != index:
            write(path, index)

        # Unresolved edits must retain their common ancestor across retries.
        synced = fingerprints(plan.remote)
        for name in plan.conflicts:
            if name in base:
                synced[name] = base[name]
            else:
                synced.pop(name, None)
        self.state.update(base=synced, conflicts=plan.conflicts, revision=revision)
        self.store.registry.save()
        result = self.status()
        result["deletions_won"] = plan.deletions
        if plan.conflicts:
            result["errors"] = [
                "conflicting edits kept locally and remotely: "
                + ", ".join(plan.conflicts)
            ]
        return result


def client(store: Store, cwd: Path) -> Sync | None:
    project = store.registry.resolve(cwd)
    if not project:
        return None
    state = binding(store, project)
    return Sync(store, project, state) if state is not None else None
