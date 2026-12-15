from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from conftest import git

from agent_memory import okf
from agent_memory.files import StoreError
from agent_memory.remote import Rejected, Remote, location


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
