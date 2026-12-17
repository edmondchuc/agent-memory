"""Explicit, one-time upgrade of legacy tracked OKF indexes."""

from pathlib import Path
from tempfile import TemporaryDirectory

from . import okf
from .clone import MAIN, validate_tree
from .files import StoreError, directory, read, write
from .git import Git


def require_ready(link: dict) -> None:
    if (
        "exchange" in link
        or link["conflicts"]
        or (not link["revision"] and link["base"])
    ):
        raise StoreError(
            "finish recovery and resolve conflicts with the previous CLI before migrating"
        )


def migrate(url: str) -> dict:
    """Move index prose aside in one normal commit, preserving Git history."""
    with TemporaryDirectory() as temp:
        repo = Git(Path(temp), url)
        repo.git("init", "--quiet", "--initial-branch=main")
        repo.git("fetch", "--no-tags", repo.url, MAIN)
        tip = repo.git("rev-parse", "FETCH_HEAD").strip()
        indexes = validate_tree(repo, tip, legacy=True)
        if not indexes:
            return {"migrated": 0, "revision": tip}
        repo.git("checkout", "--quiet", "-B", "main", tip)
        for name in sorted(indexes):
            path = repo.path / name
            text = read(path)
            okf.build_index(text, name, [], root=name == "index.md")
            if okf.START in text:
                before, _, after = okf.managed(text)
                text = before + after
            target = repo.path / "notes" / name
            if target.exists():
                raise StoreError(f"migration would overwrite existing notes for {name}")
            directory(target.parent)
            write(target, text, expected=None)
            repo.git("add", "--force", "--", f"notes/{name}")
            repo.git("rm", "--quiet", "--", name)
        repo.git(
            "commit",
            "--quiet",
            "-m",
            "chore(memory): move handwritten index notes out of generated indexes",
        )
        validate_tree(repo, "HEAD")
        repo.git("push", "--quiet", repo.url, f"HEAD:{MAIN}")
        return {
            "migrated": len(indexes),
            "revision": repo.git("rev-parse", "HEAD").strip(),
        }
