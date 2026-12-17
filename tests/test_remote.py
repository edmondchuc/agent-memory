from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from conftest import git

from agent_memory.clone import Clone
from agent_memory.files import StoreError
from agent_memory.git import location


@pytest.fixture
def bare(tmp_path):
    path = tmp_path / "memory.git"
    git(tmp_path, "init", "--bare", "-b", "main", path)
    return str(path)


def create(path, url, key):
    repo = Clone(path, url, key)
    repo.create()
    repo.fetch()
    return repo


@pytest.mark.parametrize(
    "url",
    [
        "-x",
        "https://secret@host/repo",
        "ssh://me:password@host/repo",
        "http://host",
        "",
    ],
)
def test_reject_invalid_remotes(url):
    with pytest.raises(StoreError):
        location(url)


def test_git_policy_and_commit_identity(bare, monkeypatch, tmp_path):
    import subprocess

    config = tmp_path / "gitconfig"
    config.write_text(
        "[author]\nname = Personal\nemail = author@example.test\n[committer]\nname = Person\nemail = committer@example.test\n"
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Personal Identity")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "private@example.test")
    with TemporaryDirectory() as temp:
        repo = create(Path(temp), bare, "one")
        repo.commit(initial=True)
        repo.publish()
    authors = subprocess.check_output(
        ["git", "--git-dir", bare, "log", "--format=%an %ae %cn %ce", "main"], text=True
    )
    assert (
        authors.strip()
        == "agent-memory agent-memory@localhost agent-memory agent-memory@localhost"
    )
    config.write_text('[protocol "file"]\nallow = never\n')
    with TemporaryDirectory() as temp, pytest.raises(StoreError):
        create(Path(temp), bare, "one")
    config.write_text("")
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "https")
    with TemporaryDirectory() as temp, pytest.raises(StoreError):
        create(Path(temp), bare, "one")


def test_git_url_rewrite_cannot_expand_transport_policy(bare, tmp_path, monkeypatch):
    config = tmp_path / "gitconfig"
    config.write_text(
        '[url "git://example.invalid/"]\n    insteadOf = https://example.invalid/\n'
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.delenv("GIT_ALLOW_PROTOCOL", raising=False)
    with TemporaryDirectory() as temp:
        remote = create(Path(temp), bare, "one")
        # Inspect the effective policy locally, without contacting a network.
        assert "git" not in remote.protocols.split(":")
        assert (
            remote.git(
                "ls-remote", "--get-url", "https://example.invalid/memory"
            ).strip()
            == "git://example.invalid/memory"
        )
    monkeypatch.setenv("GIT_PROTOCOL_FROM_USER", "0")
    with TemporaryDirectory() as temp, pytest.raises(StoreError):
        create(Path(temp), bare, "one")
