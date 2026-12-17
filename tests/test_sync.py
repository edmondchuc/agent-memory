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


def reject_pushes(remote):
    hook = remote / "hooks" / "pre-receive"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o700)
    return hook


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
    assert status(left)["revision"] == status(right)["revision"]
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
    assert "index.md" not in inspect(remote, "ls-tree", "--name-only", "-r", "main")
    assert "alpha.md" in fresh("bootstrap", "--role", "primary").stdout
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
        "projects/prez/same.md",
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


def test_conflicts_hidden_until_native_resolution(task):
    owner = task("owner")
    save(owner, "same", "original")
    save(owner, "other", "unrelated")
    peer = task("peer")
    change(peer, "peer version")
    change(owner, "owner version", status=1)
    state = status(owner)
    assert state["conflicts"] == ["same"]
    assert "other.md" in owner("bootstrap", "--role", "primary").stdout
    assert "same.md" not in owner("bootstrap", "--role", "primary").stdout
    for cmd in ("audit", "list"):
        assert "same" not in owner(cmd, "--scope", "project", "--json").stdout
    owner("get", "same", "--scope", "project", status=1)
    owner("sync", status=1)
    checkout = Path(state["checkout"])
    path = checkout / "projects/rdflib/same.md"
    assert "owner version" in path.read_text()
    with pytest.raises(subprocess.CalledProcessError):
        git(checkout, "rebase", "--reapply-cherry-picks", "origin/main")
    owner("get", "same", "--scope", "project", status=1)
    assert status(owner)["recovery_pending"]
    git(checkout, "checkout", "--theirs", "--", path)
    git(checkout, "add", "--", path)
    git(checkout, "-c", "core.editor=true", "rebase", "--continue")
    owner("sync")
    assert not status(owner)["conflicts"]
    peer("sync")
    assert "owner version" in get(peer, "same")


def test_stale_edit_requires_review_after_deletion(task, remote):
    owner = task("owner")
    save(owner, "same", "original")
    peer = task("peer")
    owner("remove", "same", "--scope", "project")
    assert "conflict" in change(peer, "stale", status=1).stderr
    assert "same.md" not in inspect(remote, "ls-tree", "--name-only", "-r", "main")
    assert "same.md" not in peer("list", "--scope", "project").stdout
    peer("get", "same", "--scope", "project", status=1)
    checkout = Path(status(peer)["checkout"])
    with pytest.raises(subprocess.CalledProcessError):
        git(checkout, "rebase", "--reapply-cherry-picks", "origin/main")
    git(checkout, "rebase", "--skip")
    peer("sync")
    assert not status(peer)["conflicts"]
    assert "same.md" not in peer("list", "--scope", "project").stdout


def test_failed_push_preserves_pending_and_index_notes(task, remote):
    local = task("local")
    folder = Path(json.loads(local("project", "resolve", "--json").stdout)["path"])
    index = folder / "index.md"
    index.write_text(index.read_text() + "Local notes\n")
    git(remote, "config", "receive.denyNonFastForwards", "true")
    hook = reject_pushes(remote)
    save(local, "same", "retained", status=1)
    assert "retained" in get(local, "same")
    assert status(local)["pending"] == ["same"]
    hook.unlink()
    local("sync")
    assert "Local notes" in index.read_text()
    assert "index.md" not in inspect(remote, "ls-tree", "--name-only", "-r", "main")
    assert not status(local)["pending"]


def test_missing_directory_or_corrupt_binding_never_deletes_remote(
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
    del next(iter(config["projects"].values()))["link"]["identity"]
    registry.write_text(json.dumps(config))
    owner("sync", status=1)
    assert inspect(remote, "rev-parse", "main") == before


def test_independent_add_conflict_then_forget(task):
    one = task("first")
    two = task("second")
    save(one, "same", "different")
    save(two, "same", "other", status=1)
    one("remove", "same", "--scope", "project")
    two("sync", status=1)
    assert "same" not in two("list", "--scope", "project").stdout
    assert status(two)["conflicts"] == ["same"]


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
            (folder.with_name("backup") / "index.md").read_text()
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


def test_lost_push_reply_then_removal_is_not_undone(
    task, tmp_path, monkeypatch, remote
):
    from agent_memory.clone import Clone

    owner = task("owner")
    local = local_client(tmp_path)
    (local.folder / "new.md").write_text(
        "---\ntitle: Test\ntype: project\ndescription: New\n---\nfrom owner\n"
    )
    original = Clone.git

    def interrupt(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        if args[0] == "push":
            raise OSError("lost reply")
        return result

    monkeypatch.setattr(Clone, "git", interrupt)
    with pytest.raises(OSError, match="lost reply"):
        local.exchange()
    assert "new.md" in inspect(remote, "ls-tree", "-r", "--name-only", "main")
    owner("remove", "new", "--scope", "project")
    assert "new.md" not in inspect(remote, "ls-tree", "-r", "--name-only", "main")
    assert not status(owner)["pending"]


def test_link_existing_handwritten_index(task):
    owner = task("owner", link=False)
    folder = Path(json.loads(owner("project", "init", "--json").stdout)["path"])
    index = folder / "index.md"
    index.write_text("Personal notes\n")
    owner("project", "link", "rdflib")
    owner("validate")
    assert "Personal notes" in index.read_text()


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
    from agent_memory.clone import Clone

    owner = task("owner")
    other = tmp_path / "other"
    other.mkdir()
    paused = Event()
    resume = Event()
    original = Clone.git

    def slow_git(self, *args, **kwargs):
        if args[0] == "fetch":
            paused.set()
            assert resume.wait(8)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Clone, "git", slow_git)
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
    original = sync.Clone.fetch

    def race(self):
        tip = original(self)
        path = local.folder / "same.md"
        path.write_text(path.read_text().replace("original", "manual edit"))
        return tip

    monkeypatch.setattr(sync.Clone, "fetch", race)
    with pytest.raises(StoreError, match="files changed"):
        local.exchange()
    assert "manual edit" in get(owner, "same")
    owner("sync", status=1)
    assert status(owner)["conflicts"] == ["same"]
    if operation == "write":
        assert "peer change" in get(peer, "same")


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
        if folder == local.repo.path:
            waiting.set()
        with locked(folder):
            yield

    monkeypatch.setattr(cli, "locked", observe_lock)
    args = cli.parser().parse_args(
        ["update", "same", "--scope", "project", "--body", "first update"]
    )
    with ThreadPoolExecutor() as pool:
        with locked(local.repo.path):
            future = pool.submit(
                cli.run, args, tmp_path / "owner-home", tmp_path / "owner", "update"
            )
            assert waiting.wait(10)
            assert "initial" in (local.folder / "same.md").read_text()
        result = future.result()
    assert "first update" in inspect(
        remote, "show", result["revision"] + ":projects/rdflib/same.md"
    )


@pytest.mark.parametrize("unlink", [True, False])
def test_manual_link_edit_stops_exchange(task, tmp_path, monkeypatch, unlink):
    from agent_memory.clone import Clone
    from agent_memory.files import StoreError

    owner = task("owner")
    save(owner, "same", "original")
    peer = task("peer")
    peer("remove", "same", "--scope", "project")
    local = local_client(tmp_path)
    config = local.home / "config.json"
    original = Clone.fetch

    def edit(self):
        revision = original(self)
        data = json.loads(config.read_text())
        record = data["projects"][local.project.id]
        if unlink:
            del record["link"]
        else:
            record["link"]["comment"] = "preserve"
        config.write_text(json.dumps(data))
        return revision

    monkeypatch.setattr(Clone, "fetch", edit)
    with pytest.raises(StoreError, match="link changed"):
        local.exchange()
    assert "original" in (local.folder / "same.md").read_text()
    if not unlink:
        assert "preserve" in config.read_text()


def test_compatible_line_edits_merge_without_timestamp_conflict(task):
    owner = task("owner")
    body = "first\nsecond\nthird\nfourth\nlast"
    save(owner, "same", body)
    peer = task("peer")
    change(owner, body.replace("first", "FIRST"))
    change(peer, body.replace("last", "LAST"))
    owner("sync")
    text = get(owner, "same")
    assert "FIRST" in text and "LAST" in text and "at:" not in text
    audit = json.loads(owner("audit", "--scope", "project", "--json").stdout)
    assert audit["memories"][0]["modified"]


def test_emptied_store_never_becomes_a_mass_deletion(task, remote):
    owner = task("owner")
    save(owner, "same", "important")
    folder = Path(json.loads(owner("project", "resolve", "--json").stdout)["path"])
    (folder / "index.md").unlink()
    (folder / "same.md").unlink()
    for args in [("sync",), ("init",), ("reindex",), ("project", "init")]:
        owner(*args, status=1)
    save(owner, "new", "blocked", status=1)
    assert "important" in inspect(remote, "show", "main:projects/rdflib/same.md")


def test_post_rebase_index_survives_push_failure(task, remote):
    owner = task("owner")
    save(owner, "one", "first")
    peer = task("peer")
    peer("remove", "one", "--scope", "project")
    save(peer, "two", "second")
    reject_pushes(remote)
    save(owner, "local", "pending", status=1)
    result = owner("bootstrap", "--role", "primary").stdout
    assert "one.md" not in result and "two.md" in result and "local.md" in result
    owner("validate")


def test_conflict_filters_index_but_keeps_unrelated_edits_visible(task):
    owner = task("owner")
    save(owner, "same", "old")
    save(owner, "other", "first")
    peer = task("peer")
    peer("remove", "same", "--scope", "project")
    peer("update", "other", "--scope", "project", "--body", "new")
    change(owner, "stale", status=1)
    assert status(owner)["conflicts"] == ["same"]
    index = Path(status(owner)["checkout"]) / "projects/rdflib/index.md"
    assert "same.md" not in index.read_text()
    assert "first" in get(owner, "other")
    owner("validate")


@pytest.mark.parametrize("remove", [True, False])
def test_interrupted_integration_recovers_against_deletion(
    task, tmp_path, monkeypatch, remove
):
    from agent_memory.clone import Clone

    owner = task("owner")
    peer = task("peer")
    save(peer, "new", "peer")
    if remove:
        owner("sync")
        peer("remove", "new", "--scope", "project")
    local = local_client(tmp_path)
    original = Clone.integrate

    def interrupt(self, tip):
        original(self, tip)
        raise OSError("interrupted after integration")

    monkeypatch.setattr(Clone, "integrate", interrupt)
    with pytest.raises(OSError, match="interrupted"):
        local.exchange()
    if not remove:
        peer("remove", "new", "--scope", "project")
    owner("sync")
    assert "new.md" not in owner("bootstrap", "--role", "primary").stdout
    assert not status(owner)["recovery_pending"]
    owner("validate")
