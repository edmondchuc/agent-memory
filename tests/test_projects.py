import json
from pathlib import Path

import pytest
from conftest import git


def resolve(cli, cwd):
    return json.loads(cli("project", "resolve", "--json", cwd=cwd).stdout)


def test_linked_worktrees_and_first_write(repo, tmp_path, home, cli, add):
    dirs = [repo]
    for branch in ("first", "second"):
        tree = tmp_path / "external" / branch
        git(repo, "worktree", "add", "-b", branch, tree)
        dirs.append(tree)
    for root in dirs.copy():
        nested = root / "nested" / "deep"
        nested.mkdir(parents=True)
        dirs.append(nested)

    project = resolve(cli, repo)
    assert project["project"].startswith("source-")
    assert len(project["project"].split("-")[-1]) == 16
    assert all(resolve(cli, cwd) == project for cwd in dirs)
    assert not home.exists()
    cli("init")
    assert not Path(project["path"]).exists()
    add(cwd=dirs[-1])
    for cwd in dirs:
        assert "Private details" in cli("get", "style", cwd=cwd).stdout
        cli("project", "init", cwd=cwd)
    cli("update", "style", "--body", "New correction", cwd=dirs[1])
    assert "New correction" in cli("get", "style", cwd=repo).stdout
    assert len(json.loads((home / "config.json").read_text())["projects"]) == 1
    cli("validate")


def test_clones_moves_and_scoped_discovery(repo, tmp_path, cli, add):
    first = tmp_path / "one" / "clone"
    other = tmp_path / "two" / "clone"
    git(tmp_path, "clone", repo, first)
    git(tmp_path, "clone", repo, other)
    cli("init")
    add("first-note", cwd=first)
    add("second-note", cwd=other)
    one = resolve(cli, first)
    assert one["project"] != resolve(cli, other)["project"]
    preview = cli(
        "bootstrap", "--role", "primary", "--cwd", other, GIT_DIR=str(first / ".git")
    ).stdout
    assert "second-note" in preview
    assert "first-note" not in preview and "Private details" not in preview
    moved = first.rename(tmp_path / "moved")
    assert resolve(cli, moved)["project"] != one["project"]
    assert (Path(one["path"]) / "first-note.md").exists()
    assert "first-note" not in cli("bootstrap", "--role", "primary", cwd=moved).stdout
    cli("validate")


def test_registration_nearest_ancestor_and_broken_git(tmp_path, cli, add):
    outer = tmp_path / "outer"
    inner = outer / "inner"
    child = inner / "sub"
    child.mkdir(parents=True)
    cli("init")
    add(cwd=child, status=1)
    assert not cli("bootstrap", "--role", "primary", cwd=child).stdout
    cli("project", "init", outer, PATH="")
    assert resolve(cli, child) == resolve(cli, outer)
    cli("project", "init", inner, PATH="")
    assert resolve(cli, child) == resolve(cli, inner) != resolve(cli, outer)
    add(cwd=child, PATH="")
    (child / ".git").write_text("gitdir: missing\n")
    for action in ("init", "resolve"):
        cli("project", action, child, status=1)
    add("other", cwd=child, PATH="", status=1)
    result = cli("bootstrap", "--role", "primary", cwd=child)
    assert "warning" in result.stderr and "style" not in result.stdout


def test_collision_never_adopts_existing_store(cli, repo, add):
    cli("init")
    directory = Path(resolve(cli, repo)["path"])
    directory.mkdir()
    (directory / "index.md").write_text("untouched")
    assert "collision" in add(cwd=repo, status=1).stderr
    assert (directory / "index.md").read_text() == "untouched"


@pytest.mark.parametrize("child", ["child", "part:one/nested"])
def test_broken_nested_repo_never_reads_parent(cli, add, repo, child):
    cli("init")
    add("outer-only", cwd=repo)
    nested = repo / child
    (nested / ".git").mkdir(parents=True)
    result = cli("bootstrap", "--role", "primary", cwd=nested)
    assert "outer-only" not in result.stdout
    assert "cannot resolve Git identity" in result.stderr
    cli("project", "init", nested, status=1)


def test_new_checkout_at_reused_path_does_not_inherit_memories(
    cli, repo, add, tmp_path
):
    cli("init")
    add("original", cwd=repo)
    old = repo.rename(tmp_path / "elsewhere")
    git(tmp_path, "clone", old, repo)
    result = cli("bootstrap", "--role", "primary", cwd=repo)
    assert "original.md" not in result.stdout
    assert "identity" in result.stderr
    add("new", cwd=repo, status=1)
    cli("project", "init", repo, status=1)


def test_replaced_registered_directory_fails_closed(cli, tmp_path, add):
    root = tmp_path / "folder"
    root.mkdir()
    cli("init")
    cli("project", "init", root)
    add("original", cwd=root)
    root.rename(tmp_path / "moved")
    root.mkdir()
    assert "original.md" not in cli("bootstrap", "--role", "primary", cwd=root).stdout


def test_cloud_resolution_rejects_unlinked_target(cli, repo):
    cli("init")
    cli("project", "init", repo)
    for role in ("cloud", "scheduled"):
        result = cli(
            "project",
            "resolve",
            repo,
            "--json",
            AGENT_MEMORY_ROLE=role,
            AGENT_MEMORY_MODE="read-only",
            status=1,
        )
        assert str(repo) not in result.stdout


def test_legacy_identity_requires_explicit_confirmation(cli, home, repo, add):
    cli("init")
    add("legacy", cwd=repo)
    config = home / "config.json"
    data = json.loads(config.read_text())
    del next(iter(data["projects"].values()))["identity"]
    config.write_text(json.dumps(data))
    assert "legacy.md" not in cli("bootstrap", "--role", "primary", cwd=repo).stdout
    cli("project", "init", repo)
    assert "legacy.md" in cli("bootstrap", "--role", "primary", cwd=repo).stdout


def test_same_id_isolated_by_project(cli, add, repo, tmp_path):
    second = tmp_path / "second"
    git(tmp_path, "clone", repo, second)
    cli("init")
    for cwd in (repo, second):
        add(cwd=cwd)
        cli("update", "style", "--title", cwd.name, "--body", cwd.name, cwd=cwd)
    for cwd in (repo, second):
        listing = json.loads(
            cli("bootstrap", "--role", "primary", "--json", cwd=cwd).stdout
        )
        assert set(listing) == {"project"}
        assert f"[{cwd.name}]" in listing["project"]["entries"]
        assert cli("get", "style", "--cwd", cwd).stdout.strip().endswith(cwd.name)
    cli("remove", "style", cwd=second)
    assert not cli("list", cwd=second).stdout
    assert "style.md" in cli("list", cwd=repo).stdout


@pytest.mark.parametrize("git_root", [True, False])
def test_discovery_ceiling_blocks_reads_and_writes(cli, add, repo, tmp_path, git_root):
    cli("init")
    cli("project", "init", tmp_path)
    add("outer")
    add("inner", cwd=repo)
    boundary = repo if git_root else tmp_path / "plain"
    nested = boundary / "nested"
    nested.mkdir(parents=True)
    alias = tmp_path / "alias"
    alias.symlink_to(boundary)
    expected = "inner" if git_root else "outer"
    assert expected in cli("bootstrap", "--role", "primary", cwd=nested).stdout
    for ceiling in (str(boundary), f"{boundary}/", str(alias)):
        env = {"cwd": nested, "GIT_CEILING_DIRECTORIES": ceiling}
        assert not cli("bootstrap", "--role", "primary", **env).stdout
        for name in ("outer", "inner"):
            cli("update", name, "--body", "wrong project", **env, status=1)
    assert "Private details" in cli("get", "outer").stdout
    assert "Private details" in cli("get", "inner", cwd=repo).stdout


def test_local_edit_uses_one_project_when_cwd_alias_changes(
    cli, add, home, repo, tmp_path, monkeypatch
):
    from agent_memory import cli as commands
    from agent_memory.projects import Registry

    cli("init")
    cli("project", "init", tmp_path)
    add()
    add(cwd=repo)
    alias = tmp_path / "current"
    alias.symlink_to(repo)
    original = Registry.resolve

    def redirect(self, path):
        project = original(self, path)
        alias.unlink()
        alias.symlink_to(tmp_path)
        return project

    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    monkeypatch.setattr(Registry, "resolve", redirect)
    args = commands.parser().parse_args(["update", "style", "--body", "Git only"])
    commands.run(args, home, alias, "update")
    assert "Git only" in cli("get", "style", cwd=repo).stdout
    assert "Private details" in cli("get", "style").stdout
