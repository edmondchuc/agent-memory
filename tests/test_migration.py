import subprocess
from pathlib import Path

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


def test_legacy_checkout_replays_unpublished_edits_and_keeps_original(
    cli, home, tmp_path, repo
):
    import json
    from hashlib import sha256

    from agent_memory.projects import identity

    remote, work = legacy_remote(tmp_path)
    cli("init")
    cli("remote", "add", "origin", remote)
    resolved = json.loads(cli("project", "init", repo, "--json").stdout)
    folder = Path(resolved["path"])
    original = (work / "projects/one/test.md").read_text()
    edited = original.replace("original", "pending local edit")
    (folder / "test.md").write_text(edited)
    index = folder / "index.md"
    index.write_text(index.read_text() + "Local prose\n")
    registry = home / "config.json"
    data = json.loads(registry.read_text())
    data["projects"][resolved["project"]]["link"] = {
        "name": "one",
        "revision": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=work, text=True
        ).strip(),
        "identity": identity(folder),
        "base": {"test": sha256(original.encode()).hexdigest()},
        "conflicts": {},
    }
    registry.write_text(json.dumps(data))
    cli("sync", cwd=repo, status=1)
    cli("project", "link", "one", cwd=repo, status=1)
    cli("remote", "migrate")
    cli("project", "link", "one", cwd=repo)
    active = Path(json.loads(cli("project", "resolve", repo, "--json").stdout)["path"])
    assert active != folder
    assert (
        (folder / "test.md").read_text() == (active / "test.md").read_text() == edited
    )
    assert "Local prose" in (active / "index.md").read_text()
    assert (
        "base"
        not in json.loads(registry.read_text())["projects"][resolved["project"]]["link"]
    )
    git(work, "pull", "--ff-only")
    assert (work / "projects/one/test.md").read_text() == edited
    cli("validate")


def test_legacy_conflicts_block_migration_and_discovery(cli, home, tmp_path, repo):
    import json

    from agent_memory.projects import identity

    remote, work = legacy_remote(tmp_path)
    cli("init")
    cli("remote", "add", "origin", remote)
    resolved = json.loads(cli("project", "init", repo, "--json").stdout)
    folder = Path(resolved["path"])
    (folder / "test.md").write_bytes((work / "projects/one/test.md").read_bytes())
    cli("reindex")
    registry = home / "config.json"
    data = json.loads(registry.read_text())
    data["projects"][resolved["project"]]["link"] = {
        "name": "one",
        "revision": None,
        "identity": identity(folder),
        "base": {},
        "conflicts": {"test": "f" * 64},
    }
    registry.write_text(json.dumps(data))
    assert "previous CLI" in cli("remote", "migrate", status=1).stderr
    git(remote, "cat-file", "-e", "main:index.md")
    assert "test.md" not in cli("bootstrap", "--role", "primary", cwd=repo).stdout
    assert "test.md" not in cli("list", "--scope", "project", cwd=repo).stdout
    cli("get", "--scope", "project", "test", cwd=repo, status=1)
