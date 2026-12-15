import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.fixture
def home(tmp_path):
    return tmp_path / "storage"


@pytest.fixture
def cli(tmp_path, home):
    executable = Path(sys.executable).with_name("agent-memory")

    def invoke(*args, cwd=tmp_path, status=0, stdin=None, **env):
        result = subprocess.run(
            [executable, *args],
            check=False,
            cwd=cwd,
            input=stdin,
            text=True,
            capture_output=True,
            env={
                **{
                    k: v
                    for k, v in os.environ.items()
                    if not k.startswith("AGENT_MEMORY_")
                },
                "AGENT_MEMORY_HOME": str(home),
                "HOME": str(tmp_path),
                "CODEX_HOME": str(tmp_path / ".codex"),
                "GIT_CEILING_DIRECTORIES": str(tmp_path.parent),
                **env,
            },
            timeout=15,
        )
        assert "Traceback" not in result.stderr
        assert result.returncode == status, (args, result.stdout, result.stderr)
        return result

    return invoke


@pytest.fixture
def add(cli):
    def create(name="style", scope="global", **kwargs):
        return cli(
            "add",
            name,
            "--scope",
            scope,
            "--type",
            "feedback",
            "--title",
            "Code style",
            "--description",
            "Prefer explicit names",
            "--body",
            "Private details",
            **kwargs,
        )

    return create


def git(cwd, *args):
    subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        | {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"},
    )


@pytest.fixture
def repo(tmp_path):
    if not shutil.which("git"):
        pytest.skip("Git integration requires git")
    repo = tmp_path / "source"
    git(tmp_path, "init", "-b", "main", repo)
    git(
        repo,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.com",
        "commit",
        "--allow-empty",
        "-m",
        "test: initialise fixture",
    )
    return repo
