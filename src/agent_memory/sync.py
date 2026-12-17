"""Project-only sync. The registry stores hashes and remote settings, never bodies."""

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from . import okf
from .files import StoreError, locked, read, remove, write
from .git import Rejected, location, project_key
from .merge import Merge, Snapshot, digest, fingerprints, reconcile
from .projects import Project, Registry, identity
from .remote import Remote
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
    folder = store.provision(project)
    store.registry.config["projects"][project.id]["link"] = {
        "name": key,
        "identity": identity(folder),
        "base": {},
        "conflicts": {},
        "revision": None,
    }
    store.registry.save()


def review_token(local: str, remote: str) -> str | None:
    """Bind a decision to both copies, even if another worktree syncs."""
    return digest(f"{digest(local)}:{digest(remote)}")


class Sync:
    def __init__(self, store: Store, project: Project, state: dict):
        self.project = project
        self.store = store
        self.home = store.registry.path.parent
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
            "recovery_pending": "exchange" in self.state,
            "conflicts": sorted(self.state["conflicts"]),
        }

    def show(self, name: str) -> dict:
        okf.concept_path(self.folder, name)
        with TemporaryDirectory() as temp:
            remote = Remote(Path(temp), self.url, self.key)
            if name not in remote.notes:
                raise StoreError("remote concept not found")
            path = okf.concept_path(self.folder, name)
            local = read(path) if path.exists() else None
            return {
                "reviewed": review_token(local, remote.notes[name])
                if local is not None
                else None,
                "local": local,
                "content": remote.notes[name],
            }

    def exchange(
        self,
        resolve: str | None = None,
        take: str | None = None,
        reviewed: str | None = None,
    ) -> dict:
        """Replay against the new tip on contention, never force-push."""
        # Never wait for the project lock while holding the shared home
        # lock. Unrelated writers can proceed during every Git operation.
        with locked(self.folder):
            return self.exchange_locked(resolve, take, reviewed)

    def exchange_locked(
        self,
        resolve: str | None = None,
        take: str | None = None,
        reviewed: str | None = None,
    ) -> dict:
        """Exchange while the caller holds the project directory lock."""
        for attempt in range(3):
            with locked(self.home):
                _, state = self._load()
                self._expected = state
                self.state = deepcopy(state)
                original = okf.concepts(self.folder)
                okf.lines_for(original)
            try:
                with TemporaryDirectory() as temp:
                    remote = Remote(Path(temp), self.url, self.key)
                    return self._attempt(original, remote, resolve, take, reviewed)
            except Rejected:
                if attempt == 2:
                    raise
        raise StoreError("sync retry limit reached")

    def _load(self) -> tuple[Registry, dict]:
        registry = Registry(self.home)
        key = self.folder.name
        registry.check_store(key)
        state = registry.config["projects"].get(key, {}).get("link")
        if (
            not state
            or state["name"] != self.key
            or registry.config.get("remote") != self.url
        ):
            raise StoreError("project link changed during sync")
        return registry, state

    def _checked_registry(self) -> Registry:
        registry, latest = self._load()
        if latest != self._expected:
            raise StoreError(
                "sync state changed during exchange, review before retrying"
            )
        return registry

    def _save(self) -> None:
        # Patch just this link into the latest registry under the home lock.
        registry = self._checked_registry()
        registry.config["projects"][self.folder.name]["link"] = self.state
        registry.save()
        self._expected = deepcopy(self.state)
        self.store.registry = registry

    def _unchanged(self, original: Snapshot) -> None:
        self.store.registry.check_store(self.folder.name)
        if original != okf.concepts(self.folder):
            raise StoreError("local files changed during sync, retry after review")

    def _recover(self, original: Snapshot, remote: Remote) -> None:
        exchange = self.state.pop("exchange", None)
        previous = self.state["revision"]
        if previous and (remote.index is None or not remote.contains(previous)):
            raise StoreError("remote history missing, refusing to replace local memory")
        if not exchange:
            return
        fetched = exchange["fetched"]
        if fetched and (remote.index is None or not remote.contains(fetched)):
            raise StoreError("remote project history changed during recovery")
        base = self.state["base"]
        if remote.contains(exchange["revision"]):
            if remote.index is None:
                raise StoreError("missing remote project index during recovery")
            self.state.update(
                revision=exchange["revision"], conflicts=exchange["conflicts"]
            )
            # A push may have succeeded even if we lost its reply. Imports,
            # however, may have stopped between any two local replacements.
            before, after = exchange["before"], exchange["after"]
            for name in (base.keys() | before.keys() | after.keys()) - exchange[
                "conflicts"
            ].keys():
                current = digest(original.get(name))
                # An unexpected third value could be a concurrent edit made
                # before import. Don't treat it as an edit of the remote copy.
                value = before.get(name)
                if current == after.get(name) or (
                    current and not value and name not in remote.notes
                ):
                    value = after.get(name)
                if value is None:
                    base.pop(name, None)
                else:
                    base[name] = value
        # A rejected push can still have observed two independent additions.
        # Preserve that evidence if either side has since been deleted.
        for name, value in exchange["observed"].items():
            if name not in original or name not in remote.notes:
                base.setdefault(name, value)

    def _attempt(
        self,
        original: Snapshot,
        remote: Remote,
        resolve: str | None,
        take: str | None,
        reviewed: str | None,
    ) -> dict:
        self._recover(original, remote)
        base = self.state["base"].copy()
        if resolve is not None:
            conflicts = self.state["conflicts"]
            if resolve not in conflicts or take not in ("local", "remote"):
                raise StoreError("no matching conflict")
            if (
                resolve not in original
                or resolve not in remote.notes
                or digest(remote.notes[resolve]) != conflicts[resolve]
                or reviewed != review_token(original[resolve], remote.notes[resolve])
            ):
                raise StoreError(
                    "conflict changed, sync and review both copies before resolving"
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
        okf.lines_for(plan.local)
        revision = remote.prepare(plan.remote)
        self.state["exchange"] = {
            "revision": revision,
            "fetched": remote.parent if remote.index is not None else None,
            "before": fingerprints(original),
            "after": fingerprints(plan.remote),
            "conflicts": plan.conflicts,
            "observed": {
                name: digest(remote.notes[name])
                for name in original.keys() & remote.notes.keys() - base.keys()
            },
        }
        with locked(self.home):
            self._unchanged(original)
            self._save()
        remote.push(revision)
        with locked(self.home):
            self._checked_registry()
            self._unchanged(original)
            return self._apply(original, plan, base, revision)

    def _apply(
        self, original: Snapshot, plan: Merge, base: dict, revision: str
    ) -> dict:
        index = okf.index_update(
            self.folder, self.folder.name, okf.lines_for(plan.local)
        )
        for name, text in plan.local.items():
            if original.get(name) != text:
                write(
                    okf.concept_path(self.folder, name),
                    text,
                    expected=original.get(name),
                )
        for name in original.keys() - plan.local.keys():
            remove(okf.concept_path(self.folder, name), original[name])
        index.save()

        # Unresolved edits must retain their common ancestor across retries.
        synced = fingerprints(plan.remote)
        for name in plan.conflicts:
            if name in base:
                synced[name] = base[name]
            else:
                synced.pop(name, None)
        del self.state["exchange"]
        self.state.update(base=synced, conflicts=plan.conflicts, revision=revision)
        self._save()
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
