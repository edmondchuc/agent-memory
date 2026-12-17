from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from conftest import git

from agent_memory import okf
from agent_memory.files import StoreError
from agent_memory.git import Rejected, location
from agent_memory.remote import Remote


@pytest.fixture
def bare(tmp_path):
    path = tmp_path / "memory.git"
    git(tmp_path, "init", "--bare", "-b", "main", path)
    return str(path)


def test_race_and_isolation(bare):
    note = okf.render(
        {"type": "project", "title": "Why", "description": "reason"}, "first"
    )
    with TemporaryDirectory() as first, TemporaryDirectory() as second:
        left = Remote(Path(first), bare, "one")
        right = Remote(Path(second), bare, "two")
        left.publish({"test": note})
        with pytest.raises(Rejected):
            right.publish({"test": note + "second"})
    with TemporaryDirectory() as temp:
        Remote(Path(temp), bare, "two").publish({"test": note + "second"})
    with TemporaryDirectory() as temp:
        remote = Remote(Path(temp), bare, "one")
        assert remote.notes == {"test": note}
        assert remote.publish(remote.notes) == remote.parent
        remote.publish({})
    with TemporaryDirectory() as temp:
        assert Remote(Path(temp), bare, "two").notes == {"test": note + "second"}
    with TemporaryDirectory() as temp:
        assert Remote(Path(temp), bare, "one").notes == {}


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
        Remote(Path(temp), bare, "one").publish({})
    authors = subprocess.check_output(
        ["git", "--git-dir", bare, "log", "--format=%an %ae %cn %ce", "main"], text=True
    )
    assert (
        authors.strip()
        == "agent-memory agent-memory@localhost agent-memory agent-memory@localhost"
    )
    config.write_text('[protocol "file"]\nallow = never\n')
    with TemporaryDirectory() as temp, pytest.raises(StoreError):
        Remote(Path(temp), bare, "one")
    config.write_text("")
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "https")
    with TemporaryDirectory() as temp, pytest.raises(StoreError):
        Remote(Path(temp), bare, "one")


def test_corrupt_shared_index_is_not_ignored(bare, tmp_path):
    with TemporaryDirectory() as temp:
        Remote(Path(temp), bare, "one").publish({})
    work = tmp_path / "manual"
    git(tmp_path, "clone", bare, work)
    (work / "projects/index.md").write_text("<!-- agent-memory:start -->\n")
    git(
        work,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.com",
        "commit",
        "-am",
        "test: break index",
    )
    git(work, "push", "origin", "main")
    with TemporaryDirectory() as temp, pytest.raises(StoreError):
        Remote(Path(temp), bare, "one").publish({})


def test_repair_all_indexes_preserves_notes(bare, tmp_path):
    work = tmp_path / "manual"
    git(tmp_path, "clone", bare, work)
    for directory in ("", "projects", "projects/one"):
        folder = work / directory
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "index.md").write_text(
            ("" if directory else okf.ROOT_HEADER) + "User note\n"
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
        "test: add handwritten indexes",
    )
    git(work, "push", "origin", "main")
    with TemporaryDirectory() as temp:
        Remote(Path(temp), bare, "one").publish({})
    git(work, "pull", "--ff-only")
    for file, entry in (
        ("index.md", "projects/index.md"),
        ("projects/index.md", "one/index.md"),
        ("projects/one/index.md", okf.START),
    ):
        text = (work / file).read_text()
        assert "User note" in text and entry in text


def test_git_url_rewrite_cannot_expand_transport_policy(bare, tmp_path, monkeypatch):
    config = tmp_path / "gitconfig"
    config.write_text(
        '[url "git://example.invalid/"]\n    insteadOf = https://example.invalid/\n'
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.delenv("GIT_ALLOW_PROTOCOL", raising=False)
    with TemporaryDirectory() as temp:
        remote = Remote(Path(temp), bare, "one")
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
        Remote(Path(temp), bare, "one")
