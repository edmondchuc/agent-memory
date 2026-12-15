import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from conftest import git


@pytest.fixture
def remote(tmp_path):
    target = tmp_path / "memory.git"
    git(tmp_path, "init", "--bare", "-b", "main", target)
    return target


def inspect(remote, *args):
    return subprocess.check_output(["git", "--git-dir", remote, *args], text=True)


@pytest.fixture
def task(cli, remote, repo, tmp_path):
    def create(name, key="rdflib", *, link=True):
        root = tmp_path / name
        git(tmp_path, "clone", repo, root)

        def run(*args, **kwargs):
            return cli(
                *args,
                cwd=root,
                AGENT_MEMORY_HOME=str(tmp_path / (name + "-home")),
                **kwargs,
            )

        run("init")
        run("remote", "add", "origin", remote)
        if link:
            run("project", "link", key)
        return run

    return create


def save(run, key, body, **kwargs):
    return run(
        "add",
        key,
        "--scope",
        "project",
        "--title",
        key,
        "--description",
        "a fact",
        "--type",
        "project",
        "--body",
        body,
        **kwargs,
    )


def get(run, key):
    return run("get", key, "--scope", "project").stdout


def change(run, body, **kwargs):
    return run("update", "same", "--scope", "project", "--body", body, **kwargs)


def status(run):
    return json.loads(run("sync", "status", "--json").stdout)


def test_concurrent_cloud_tasks_and_local_roundtrip(task, remote):
    local, left, right = task("local"), task("a"), task("b")
    cloud = {"AGENT_MEMORY_ROLE": "cloud"}
    assert status(left) == status(right)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(save, run, name, body, **cloud)
            for run, name, body in [
                (left, "alpha", "offline install"),
                (right, "beta", "check release"),
            ]
        ]
        for future in futures:
            assert "pending: []" in future.result().stdout
    local("sync")
    assert "offline install" in get(local, "alpha")
    assert "check release" in get(local, "beta")
    local("update", "alpha", "--scope", "project", "--body", "local correction")
    fresh = task("fresh")
    assert (
        "local correction"
        in fresh("get", "alpha", "--scope", "project", **cloud).stdout
    )
    assert not status(fresh)["pending"]
    assert "alpha.md" in inspect(remote, "show", "main:projects/rdflib/index.md")
    fresh("validate")


def test_cross_project_exclusion_and_modes(task, remote):
    left = task("left")
    right = task("right", "prez")
    save(left, "same", "RDFLib only")
    save(right, "same", "Prez only")
    before = inspect(remote, "rev-parse", "main:projects/prez")
    left(
        "add",
        "secret",
        "--scope",
        "global",
        "--title",
        "Personal",
        "--description",
        "Private",
        "--type",
        "user",
        "--body",
        "personal only",
    )
    change(left, "updated")
    assert before == inspect(remote, "rev-parse", "main:projects/prez")
    assert "Prez only" in get(right, "same")
    assert "updated" in get(left, "same")
    files = inspect(remote, "ls-tree", "--name-only", "-r", "main")
    assert set(files.splitlines()) == {
        "index.md",
        "projects/index.md",
        "projects/prez/index.md",
        "projects/prez/same.md",
        "projects/rdflib/index.md",
        "projects/rdflib/same.md",
    }
    assert "personal only" not in inspect(
        remote, "show", "main:projects/rdflib/same.md"
    )
    for role in ("cloud", "scheduled"):
        env = {"AGENT_MEMORY_ROLE": role, "AGENT_MEMORY_MODE": "read-only"}
        data = json.loads(left("bootstrap", "--json", **env).stdout)
        assert set(data) == {"project"}
        left("list", "--scope", "global", **env, status=1)
        change(left, "no", **env, status=1)
        left("sync", **env, status=1)
        assert "updated" in left("get", "same", "--scope", "project", **env).stdout
    other = task("new", link=False)
    assert "same" not in other("bootstrap", "--role", "primary").stdout
    assert not status(other)["linked"]
    other("sync", "--if-linked")
    other("project", "link", "../other", status=1)
    left("project", "link", "prez", status=1)


def test_offline_pending_survives_and_retries(task, remote, tmp_path):
    owner = task("local")
    away = remote.rename(tmp_path / "offline")
    result = save(owner, "same", "pending note", status=1)
    assert "saved locally" in result.stderr
    assert status(owner)["pending"] == ["same"]
    assert "pending note" in get(owner, "same")
    assert "same.md" in owner("bootstrap", "--role", "primary").stdout
    away.rename(remote)
    owner("sync")
    assert not status(owner)["pending"]
    assert "pending note" in get(task("later"), "same")


@pytest.mark.parametrize("choice", ["local", "remote"])
def test_competing_updates_need_explicit_resolution(task, choice):
    local = task("local")
    save(local, "same", "start")
    peer = task("peer")
    change(peer, "peer changes")
    change(local, "local changes", status=1)
    assert status(local)["conflicts"] == ["same"]
    assert "local changes" in get(local, "same")
    comparison = local("sync", "show", "same").stdout
    assert "peer changes" in comparison and "local changes" in comparison

    def token():
        comparison = json.loads(local("sync", "show", "same", "--json").stdout)
        assert comparison["local"] == get(local, "same")
        assert comparison["content"] == get(peer, "same")
        return comparison["reviewed"]

    def resolve(reviewed, status=0):
        local(
            "sync",
            "resolve",
            "same",
            "--take",
            choice,
            "--reviewed",
            reviewed,
            status=status,
        )

    first = token()
    local("sync", status=1)
    change(peer, "newer changes")
    resolve(first, status=1)
    local("sync", status=1)
    resolve(first, status=1)
    second = token()
    change(local, "updated local changes", status=1)
    resolve(second, status=1)
    assert "updated local changes" in get(local, "same")
    assert "newer changes" in get(peer, "same")
    resolve(token())
    peer("sync")
    assert get(peer, "same") == get(local, "same")
    assert ("newer changes" if choice == "remote" else "local changes") in get(
        peer, "same"
    )
    assert status(local)["conflicts"] == []


def test_stale_edit_cannot_restore_removed_memory(task, remote):
    local = task("local")
    save(local, "same", "original")
    peer = task("peer")
    local("remove", "same", "--scope", "project")
    assert "deletion" in change(peer, "stale", status=1).stderr
    peer("sync")
    assert "same.md" not in inspect(remote, "ls-tree", "--name-only", "-r", "main")
    assert "same" not in peer("list", "--scope", "project").stdout


def test_failed_push_preserves_pending_and_index_notes(task, remote):
    local = task("local")
    folder = Path(json.loads(local("project", "resolve", "--json").stdout)["path"])
    index = folder / "index.md"
    index.write_text(index.read_text() + "Local notes\n")
    git(remote, "config", "receive.denyNonFastForwards", "true")
    hook = remote / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o700)
    save(local, "same", "retained", status=1)
    assert "retained" in get(local, "same")
    assert status(local)["pending"] == ["same"]
    hook.unlink()
    local("sync")
    assert "Local notes" in index.read_text()
    assert "Local notes" not in inspect(remote, "show", "main:projects/rdflib/index.md")
    assert not status(local)["pending"]


def test_missing_directory_or_corrupt_baseline_never_deletes_remote(
    task, remote, tmp_path
):
    owner = task("owner")
    save(owner, "same", "kept")
    before = inspect(remote, "rev-parse", "main")
    path = Path(json.loads(owner("project", "resolve", "--json").stdout)["path"])
    moved = path.rename(tmp_path / "moved")
    for command in [("init",), ("project", "init"), ("sync",), ("reindex",)]:
        owner(*command, status=1)
    save(owner, "new", "local", status=1)
    moved.rename(path)
    registry = tmp_path / "owner-home/config.json"
    config = json.loads(registry.read_text())
    del config["projects"][path.name]["link"]["revision"]
    registry.write_text(json.dumps(config))
    owner("sync", status=1)
    assert inspect(remote, "rev-parse", "main") == before


def test_independent_add_conflict_then_forget(task):
    one = task("first")
    two = task("second")
    save(one, "same", "different")
    save(two, "same", "other", status=1)
    one("remove", "same", "--scope", "project")
    two("sync")
    assert "same" not in two("list", "--scope", "project").stdout
    assert not status(two)["pending"]


def test_remote_symlink_rejected_before_local_changes(task, remote, tmp_path):
    local = task("local")
    save(local, "same", "safe")
    other = tmp_path / "external"
    git(tmp_path, "clone", remote, other)
    (other / "projects/rdflib/bad.md").symlink_to(tmp_path / "outside")
    git(other, "add", "projects/rdflib/bad.md")
    git(
        other,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.com",
        "commit",
        "-m",
        "test: add unsafe link",
    )
    git(other, "push", "origin", "main")
    before = status(local)
    assert "symlink" in local("sync", status=1).stderr
    assert before == status(local) and "safe" in get(local, "same")


def test_manual_edits_and_worktree_share_a_link(task, remote, tmp_path):
    local = task("local")
    save(local, "same", "first version")
    tree = tmp_path / "worktree"
    git(tmp_path / "local", "worktree", "add", "-b", "refactor", tree)
    peer = task("peer")
    folder = Path(json.loads(local("project", "resolve", "--json").stdout)["path"])
    path = folder / "same.md"
    path.write_text(path.read_text().replace("first version", "manual edit"))
    assert status(local)["pending"] == ["same"]
    local("sync", "--cwd", tree)
    assert not status(local)["pending"]
    peer("sync")
    assert get(peer, "same") == path.read_text()
    assert inspect(remote, "show", "main:projects/rdflib/same.md") == path.read_text()


def test_cloud_access_is_bound_to_one_project(task, tmp_path, repo):
    owner = task("local")
    other = tmp_path / "other"
    git(tmp_path, "clone", repo, other)
    owner("project", "link", "prez", "--cwd", other)
    env = {"AGENT_MEMORY_ROLE": "cloud"}
    owner("list", "--scope", "project", status=1, **env)
    env["AGENT_MEMORY_PROJECT"] = "rdflib"
    owner("list", "--scope", "project", **env)
    owner("sync", "--cwd", other, status=1, **env)
    assert not owner("bootstrap", "--cwd", other, **env).stdout


@pytest.mark.parametrize("copy_index", [True, False])
def test_empty_replacement_store_cannot_delete_remote(task, remote, copy_index):
    owner = task("owner")
    save(owner, "known", "preserve")
    folder = Path(json.loads(owner("project", "resolve", "--json").stdout)["path"])
    folder.rename(folder.with_name("backup"))
    folder.mkdir()
    if copy_index:
        (folder / "index.md").write_text(
            (folder.parents[1] / "global/index.md").read_text()
        )
    for args in [("sync",), ("init",), ("reindex",), ("project", "init")]:
        owner(*args, status=1)
    save(owner, "extra", "blocked", status=1)
    assert "preserve" in inspect(remote, "show", "main:projects/rdflib/known.md")


def test_remote_rollback_never_implies_deletion(task, remote):
    owner = task("owner")
    first = status(owner)["revision"]
    save(owner, "known", "preserve")
    git(remote, "update-ref", "refs/heads/main", first)
    owner("sync", status=1)
    assert "preserve" in get(owner, "known")


def local_client(tmp_path):
    from agent_memory.store import Store
    from agent_memory.sync import client

    result = client(Store(tmp_path / "owner-home"), tmp_path / "owner")
    assert result
    return result


@pytest.mark.parametrize("action", ["import", "import-local-remove", "publish"])
def test_interrupted_confirmation_then_forget(
    task, tmp_path, monkeypatch, remote, action
):
    from agent_memory.projects import Registry

    peer = task("peer")
    owner = task("owner")
    local = local_client(tmp_path)
    if action.startswith("import"):
        save(peer, "new", "from peer")
    else:
        local.store.mutate(
            "add",
            "project",
            tmp_path / "owner",
            "new",
            {"title": "New", "type": "project", "description": "test"},
            "local",
            [],
        )
    original = Registry.save

    def interrupt(registry):
        if (local.folder / "new.md").exists() and "new" in registry.config["projects"][
            local.folder.name
        ]["link"]["base"]:
            raise OSError("interrupted after exchange")
        original(registry)

    with monkeypatch.context() as patch:
        patch.setattr(Registry, "save", interrupt)
        with pytest.raises(OSError, match="interrupted"):
            local.exchange()
    assert status(owner)["recovery_pending"]
    assert "new.md" in inspect(remote, "ls-tree", "-r", "--name-only", "main")
    (peer if action == "import" else owner)("remove", "new", "--scope", "project")
    owner("sync")
    assert not (local.folder / "new.md").exists()
    assert "new.md" not in inspect(remote, "ls-tree", "-r", "--name-only", "main")


def test_new_conflict_deleted_during_push_retry(task, tmp_path, monkeypatch):
    from agent_memory.remote import Remote

    peer = task("peer")
    owner = task("owner")
    local = local_client(tmp_path)
    save(peer, "new", "their note")
    for name in ("new", "independent"):
        local.store.mutate(
            "add",
            "project",
            tmp_path / "owner",
            name,
            {"title": name, "type": "project", "description": "test"},
            "mine",
            [],
        )
    original = Remote.git
    raced = False

    def racing_git(self, *args, **kwargs):
        nonlocal raced
        if args[0] == "push" and not raced:
            raced = True
            peer("remove", "new", "--scope", "project")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Remote, "git", racing_git)
    local.exchange()
    peer("sync")
    assert raced and not (local.folder / "new.md").exists()
    assert "independent" in get(peer, "independent")
    assert not status(owner)["pending"]


def test_interrupted_peer_deletion_then_stale_edit(task, tmp_path, monkeypatch, remote):
    owner = task("owner")
    save(owner, "same", "initial")
    peer = task("peer")
    peer("remove", "same", "--scope", "project")
    local = local_client(tmp_path)
    original = Path.unlink

    def interrupt(path, *args, **kwargs):
        if path == local.folder / "same.md":
            raise OSError("stop before removal")
        return original(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", interrupt)
        with pytest.raises(OSError, match="stop before removal"):
            local.exchange()
    assert "deletion" in change(owner, "stale edit", status=1).stderr
    assert "same.md" not in inspect(remote, "ls-tree", "-r", "--name-only", "main")


def test_link_existing_handwritten_index(task):
    owner = task("owner", link=False)
    folder = Path(json.loads(owner("project", "init", "--json").stdout)["path"])
    index = folder / "index.md"
    index.write_text("Personal notes\n")
    owner("project", "link", "rdflib")
    owner("validate")
    assert "Personal notes" in index.read_text()


def test_interrupted_import_then_rollback(task, tmp_path, monkeypatch, remote):
    from agent_memory.projects import Registry

    owner = task("owner")
    peer = task("peer")
    first = status(owner)["revision"]
    save(peer, "new", "from peer")
    local = local_client(tmp_path)
    original = Registry.save

    def interrupt(registry):
        if (local.folder / "new.md").exists():
            raise OSError("interrupted")
        original(registry)

    with monkeypatch.context() as patch:
        patch.setattr(Registry, "save", interrupt)
        with pytest.raises(OSError, match="interrupted"):
            local.exchange()
    git(remote, "update-ref", "refs/heads/main", first)
    owner("sync", status=1)
    assert "from peer" in get(owner, "new")
    assert inspect(remote, "rev-parse", "main").strip() == first


def test_task_scope_survives_changed_cwd(task, tmp_path, monkeypatch):
    from agent_memory.files import StoreError
    from agent_memory.store import Store
    from agent_memory.sync import require_task_project

    owner = task("owner")
    other = tmp_path / "other"
    other.mkdir()
    owner("project", "init", other)
    owner("project", "link", "another", "--cwd", other)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    current = tmp_path / "current"
    current.symlink_to(tmp_path / "owner")
    store = Store(tmp_path / "owner-home")
    require_task_project(store, current, "rdflib")
    current.unlink()
    current.symlink_to(other)
    with pytest.raises(StoreError, match="project changed"):
        store.scope("project", current)


def test_slow_git_does_not_block_unrelated_writers(task, tmp_path, monkeypatch):
    from threading import Event

    from agent_memory import cli
    from agent_memory.remote import Remote

    owner = task("owner")
    other = tmp_path / "other"
    other.mkdir()
    paused = Event()
    resume = Event()
    original = Remote.git

    def slow_git(self, *args, **kwargs):
        if args[0] == "ls-remote":
            paused.set()
            assert resume.wait(8)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Remote, "git", slow_git)
    with ThreadPoolExecutor() as pool:
        future = pool.submit(
            cli.run,
            cli.parser().parse_args(["sync"]),
            tmp_path / "owner-home",
            tmp_path / "owner",
            "sync",
        )
        try:
            assert paused.wait(5)
            owner("project", "init", other)
            assert not future.done()
        finally:
            resume.set()
        assert not future.result()["pending"]
    assert json.loads(owner("project", "resolve", other, "--json").stdout)["registered"]


@pytest.mark.parametrize("operation", ["write", "remove"])
def test_manual_edit_during_apply_survives(task, tmp_path, monkeypatch, operation):
    from agent_memory import sync
    from agent_memory.files import StoreError

    owner = task("owner")
    save(owner, "same", "original")
    local = local_client(tmp_path)
    peer = task("peer")
    if operation == "write":
        change(peer, "peer change")
    else:
        peer("remove", "same", "--scope", "project")
    operation_fn = getattr(sync, operation)

    def race(path, *args, **kwargs):
        path.write_text(path.read_text().replace("original", "manual edit"))
        operation_fn(path, *args, **kwargs)

    monkeypatch.setattr(sync, operation, race)
    with pytest.raises(StoreError, match="file changed"):
        local.exchange()
    assert "manual edit" in get(owner, "same")
    if operation == "write":
        owner("sync", status=1)
        assert "manual edit" in get(owner, "same")
        assert "peer change" in get(peer, "same")


def test_review_cannot_override_deleted_local_copy(task):
    owner = task("owner")
    save(owner, "same", "start")
    peer = task("peer")
    change(peer, "peer changes")
    change(owner, "local changes", status=1)
    folder = Path(json.loads(owner("project", "resolve", "--json").stdout)["path"])
    (folder / "same.md").unlink()
    comparison = json.loads(owner("sync", "show", "same", "--json").stdout)
    assert comparison["local"] is None and comparison["reviewed"] is None
    owner("sync", "resolve", "same", "--take", "remote", "--reviewed", "none", status=1)
    assert not (folder / "same.md").exists()
    owner("sync")
    peer("sync")
    assert "same.md" not in peer("list", "--scope", "project").stdout


def test_same_project_waits_before_editing(task, tmp_path, monkeypatch, remote):
    from contextlib import contextmanager
    from threading import Event

    from agent_memory import cli
    from agent_memory.files import locked

    owner = task("owner")
    save(owner, "same", "initial")
    local = local_client(tmp_path)
    waiting = Event()

    @contextmanager
    def observe_lock(folder):
        if folder == local.folder:
            waiting.set()
        with locked(folder):
            yield

    monkeypatch.setattr(cli, "locked", observe_lock)
    args = cli.parser().parse_args(
        ["update", "same", "--scope", "project", "--body", "first update"]
    )
    with ThreadPoolExecutor() as pool:
        with locked(local.folder):
            future = pool.submit(
                cli.run, args, tmp_path / "owner-home", tmp_path / "owner", "update"
            )
            assert waiting.wait(10)
            assert "initial" in get(owner, "same")
        result = future.result()
    assert "first update" in inspect(
        remote, "show", result["revision"] + ":projects/rdflib/same.md"
    )


def test_manual_link_edit_stops_exchange(task, tmp_path, monkeypatch):
    from agent_memory.files import StoreError
    from agent_memory.remote import Remote

    task("owner")
    local = local_client(tmp_path)
    config = local.store.registry.path
    original = Remote.prepare

    def edit(self, notes):
        revision = original(self, notes)
        data = json.loads(config.read_text())
        data["projects"][local.folder.name]["link"]["comment"] = "preserve"
        config.write_text(json.dumps(data))
        return revision

    monkeypatch.setattr(Remote, "prepare", edit)
    with pytest.raises(StoreError, match="sync state changed"):
        local.exchange()
    assert "preserve" in config.read_text()


def test_unlinked_during_push_never_applies_peer_deletion(task, tmp_path, monkeypatch):
    from agent_memory.files import StoreError
    from agent_memory.remote import Remote

    owner = task("owner")
    save(owner, "same", "original")
    peer = task("peer")
    peer("remove", "same", "--scope", "project")
    local = local_client(tmp_path)
    config = local.store.registry.path
    original = Remote.push

    def unlink(self, revision):
        original(self, revision)
        data = json.loads(config.read_text())
        del data["projects"][local.folder.name]["link"]
        config.write_text(json.dumps(data))

    monkeypatch.setattr(Remote, "push", unlink)
    with pytest.raises(StoreError, match="link changed"):
        local.exchange()
    assert "original" in get(owner, "same")
    assert not status(owner)["linked"]
