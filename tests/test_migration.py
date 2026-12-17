
import pytest
from conftest import git

from agent_memory import okf
from agent_memory.files import StoreError
from agent_memory.migration import migrate


def legacy_remote(tmp_path, *, malformed=False):
    remote = tmp_path / "memory.git"
    git(tmp_path, "init", "--bare", "-b", "main", remote)
    work = tmp_path / "legacy"
    git(tmp_path, "clone", remote, work)
    for name in ("", "projects", "projects/one"):
        folder = work / name
        folder.mkdir(parents=True, exist_ok=True)
        index = okf.build_index(
            None, "Test", ["obsolete generated entry"], root=not name
        )
        (folder / "index.md").write_text(index + "Handwritten note\n")
    if malformed:
        (work / "projects/index.md").write_text(okf.START)
    (work / "projects/one/test.md").write_text(
        okf.render(
            {"title": "Test", "description": "Test", "type": "project"}, "original"
        )
    )
    git(work, "add", ".")
    git(
        work,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.com",
        "commit",
        "-m",
        "test: old memory",
    )
    git(work, "push", "origin", "main")
    return remote, work


def test_upgrade_preserves_history_concepts_and_prose(tmp_path):
    remote, work = legacy_remote(tmp_path)
    before = (work / "projects/one/test.md").read_bytes()
    assert migrate(str(remote))["migrated"] == 3
    assert migrate(str(remote))["migrated"] == 0
    git(work, "pull", "--ff-only")
    assert (work / "projects/one/test.md").read_bytes() == before
    for name in ("", "projects", "projects/one"):
        assert not (work / name / "index.md").exists()
        text = (work / "notes" / name / "index.md").read_text()
        assert "Handwritten note" in text and "obsolete generated entry" not in text
    git(work, "cat-file", "-e", "HEAD^:projects/one/index.md")


def test_upgrade_malformed_index_does_not_publish(tmp_path):
    remote, _ = legacy_remote(tmp_path, malformed=True)
    with pytest.raises(StoreError):
        migrate(str(remote))
    git(remote, "cat-file", "-e", "main:projects/index.md")
