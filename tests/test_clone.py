import pytest
from conftest import git

from agent_memory import okf
from agent_memory.clone import Clone, conflicts
from agent_memory.files import StoreError
from agent_memory.git import Rejected


@pytest.fixture
def clones(tmp_path):
    origin = tmp_path / "memory.git"
    git(tmp_path, "init", "--bare", "-b", "main", origin)

    def make(name, key="one"):
        path = tmp_path / name
        path.mkdir()
        repo = Clone(path, str(origin), key)
        repo.create()
        tip = repo.fetch()
        if tip:
            repo.git("checkout", "-B", "main", tip)
        else:
            repo.commit(initial=True)
            repo.publish()
        repo.folder.mkdir(parents=True, exist_ok=True)
        (repo.folder / "index.md").write_text("local index")
        return repo

    return make


def note(body):
    return okf.render(
        {"title": "Test", "description": "Memory", "type": "project"}, body
    )


def put(repo, name, body):
    (repo.folder / (name + ".md")).write_text(note(body))
    repo.commit()


def test_push_can_advance_tracking_ref_before_publish_returns(clones, monkeypatch):
    repo = clones("local")
    put(repo, "a", "ours")
    git = repo.git

    def push_with_tracking(*args, **kwargs):
        if args[0] == "push":
            # A named remote updates the tracking ref even on older Git.
            return git("push", "--quiet", "origin", args[-1])
        return git(*args, **kwargs)

    monkeypatch.setattr(repo, "git", push_with_tracking)
    repo.publish()
    assert repo.upstream() == git("rev-parse", "HEAD").strip()
    assert not repo.pending()


def test_independent_commits_and_sparse_checkout(clones):
    left = clones("left")
    right = clones("right")
    put(left, "a", "ours")
    put(right, "b", "theirs")
    left.publish()
    with pytest.raises(Rejected):
        right.publish()
    tip = right.fetch()
    assert right.pending() == {"b"}
    right.integrate(tip)
    right.publish()
    assert not right.pending()
    assert set(okf.concepts(right.folder)) == {"a", "b"}
    assert "index.md" not in right.git("ls-files")
    other = clones("other", "two")
    assert not (other.path / "projects/one").exists()
    put(other, "a", "unrelated")
    other.publish()
    assert okf.concepts(clones("again").folder) == okf.concepts(right.folder)


def test_rebase_aborts_conflict_and_keeps_deletion(clones):
    left = clones("left")
    put(left, "a", "original")
    left.publish()
    right = clones("right")
    (left.folder / "a.md").unlink()
    left.commit()
    left.publish()
    put(right, "a", "stale")
    before = right.git("rev-parse", "HEAD")
    with pytest.raises(StoreError, match="conflict"):
        right.integrate(right.fetch())
    assert conflicts(right.path) == {"a"}
    assert right.git("rev-parse", "HEAD") == before
    assert not right.dirty()
    with pytest.raises(StoreError, match="conflict"):
        right.integrate(right.fetch())


def test_foreign_commits_even_if_reverted_are_blocked(clones):
    repo = clones("owner")
    (repo.path / "secret").write_text("private")
    repo.git("add", "--sparse", "secret")
    repo.git("commit", "-m", "test: accidental commit")
    repo.git("revert", "--no-edit", "HEAD")
    with pytest.raises(StoreError):
        repo.publish()
    assert repo.git("rev-parse", "origin/main") == repo.git("rev-parse", "HEAD~2")


def test_later_unreplayed_deletions_are_also_hidden(clones):
    left = clones("left")
    for name in ("a", "b"):
        put(left, name, "initial")
    left.publish()
    right = clones("right")
    for name in ("a", "b"):
        put(right, name, "stale")
        (left.folder / f"{name}.md").unlink()
    left.commit()
    left.publish()
    with pytest.raises(StoreError, match="conflict"):
        right.integrate(right.fetch())
    assert conflicts(right.path) == {"a", "b"}


def test_patch_id_whitespace_collision_does_not_discard_changes(clones):
    left = clones("left")
    put(left, "a", "initial")
    left.publish()
    right = clones("right")
    put(left, "a", "a b")
    left.publish()
    put(right, "a", "ab")
    with pytest.raises(StoreError, match="conflict"):
        right.integrate(right.fetch())
    assert okf.concepts(right.folder)["a"] == note("ab")


def test_git_cannot_relocate_edits_across_projects(clones):
    left = clones("left")
    put(left, "a", "initial")
    left.publish()
    right = clones("right")
    put(right, "a", "local")
    (left.folder / "a.md").unlink()
    left.commit()
    left.publish()
    other = clones("other", "two")
    put(other, "b", "initial")
    other.publish()
    with pytest.raises(StoreError, match="conflict"):
        right.integrate(right.fetch())
    assert conflicts(right.path) == {"a"}
    assert not (right.path / "projects/two").exists()
    assert not right.dirty()


def test_global_excludes_do_not_discard_concepts(clones, tmp_path):
    repo = clones("owner")
    excludes = tmp_path / "ignored"
    excludes.write_text("projects/\n")
    repo.git("config", "core.excludesFile", str(excludes))
    put(repo, "pending", "preserve")
    assert repo.pending() == {"pending"}


def test_unresolved_text_markers_cannot_be_pushed(clones):
    repo = clones("owner")
    with pytest.raises(StoreError, match="markers"):
        put(repo, "conflict", "<<<<<<< HEAD\nfirst\n=======\nsecond\n>>>>>>> change")
    assert not repo.outgoing()


def test_concurrent_add_then_forget_blocks_offline_recreation(clones, monkeypatch):
    left = clones("left")
    right = clones("right")
    put(left, "same", "shared")
    left.publish()
    (left.folder / "same.md").unlink()
    left.commit()
    left.publish()
    monkeypatch.setenv("GIT_AUTHOR_DATE", "2001-01-01T12:00:00+00:00")
    put(right, "same", "shared")
    with pytest.raises(StoreError, match="conflict"):
        right.integrate(right.fetch())
    assert conflicts(right.path) == {"same"}
