"""Persistent sparse memory checkouts. Git owns both history and reconciliation."""

import json
import re
from pathlib import Path

from . import okf
from .files import StoreError, check, read, write
from .git import Git, project_key

MAIN = "refs/heads/main"
UPSTREAM = "refs/remotes/origin/main"
CONCEPT = re.compile(
    r"projects/([a-z0-9][a-z0-9_-]{0,119})/([a-z0-9][a-z0-9_-]{0,119})\.md"
)
INDEX = re.compile(r"(?:projects/(?:[a-z0-9][a-z0-9_-]{0,119}/)?)?index\.md")


def paths(output: str) -> set[str]:
    return set(output.split("\0")) - {""}


def validate_tree(repo: Git, ref: str, *, legacy: bool = False) -> list[str]:
    """Check paths before Git can materialise them, including sparse parents."""
    indexes = []
    for row in repo.git("ls-tree", "-r", "-z", ref).split("\0"):
        if not row:
            continue
        header, name = row.split("\t", 1)
        if not header.startswith("100644 blob "):
            raise StoreError(
                "unsupported symlink, executable or submodule in memory history"
            )
        if INDEX.fullmatch(name):
            if not legacy:
                raise StoreError(
                    "tracked indexes require coordinated 'remote migrate' before linking"
                )
            indexes.append(name)
        elif not (
            CONCEPT.fullmatch(name)
            or name.startswith("notes/")
            and INDEX.fullmatch(name.removeprefix("notes/"))
        ):
            raise StoreError("unexpected path in memory repository")
    return indexes


def busy(path: Path) -> bool:
    return any(
        (path / ".git" / item).exists()
        for item in (
            "rebase-merge",
            "rebase-apply",
            "MERGE_HEAD",
            "CHERRY_PICK_HEAD",
            "REVERT_HEAD",
            "sequencer",
        )
    )


def notice(path: Path) -> Path:
    return path / ".git" / "agent-memory-conflicts"


def conflicts(path: Path) -> set[str]:
    marker = notice(path)
    check(marker)
    if not marker.exists():
        return set()
    data = json.loads(read(marker))
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("ids"), list)
        or not data["ids"]
        or not re.fullmatch("[0-9a-f]{40,64}", str(data.get("upstream", "")))
    ):
        raise StoreError("invalid conflict notice")
    for name in data["ids"]:
        if not isinstance(name, str):
            raise StoreError("invalid conflict ID")
        okf.concept_path(path, name)
    return set(data["ids"])


class Clone(Git):
    def __init__(self, path: Path, url: str, key: str):
        super().__init__(path, url)
        self.key = project_key(key)
        self.prefix = f"projects/{self.key}/"
        self.folder = self.path / self.prefix

    def create(self) -> None:
        """Initialise a sparse clone without checking out an unvalidated tree."""
        self.git("init", "--quiet", "--initial-branch=main")
        self.git("remote", "add", "origin", self.url)
        self.git(
            "config", "remote.origin.fetch", "refs/heads/main:refs/remotes/origin/main"
        )
        self.git("config", "branch.main.remote", "origin")
        self.git("config", "branch.main.merge", MAIN)
        self.git("config", "merge.renames", "false")
        self.git("config", "user.name", "agent-memory")
        self.git("config", "user.email", "agent-memory@localhost")
        self.git(
            "sparse-checkout",
            "set",
            "--no-cone",
            "--stdin",
            stdin=f"/{self.prefix}*.md\n!/{self.prefix}index.md\n!/{self.prefix}log.md\n",
        )
        exclude = self.path / ".git/info/exclude"
        previous = read(exclude) if exclude.exists() else None
        write(
            exclude,
            (previous or "")
            + f"\n!/projects/\n!/{self.prefix}\n!/{self.prefix}*.md\n/{self.prefix}index.md\n",
            expected=previous,
        )

    def upstream(self) -> str | None:
        return self.git("rev-parse", "--revs-only", UPSTREAM).strip() or None

    def ancestor(self, older: str, newer: str) -> bool:
        return not self.git("rev-list", "-1", older, "--not", newer).strip()

    def fetch(self) -> str | None:
        previous = self.upstream()
        if not previous and not self.git("ls-remote", "--heads", self.url):
            return None
        # Fetch to FETCH_HEAD first. A failed check must not advance origin/main.
        self.git("fetch", "--quiet", "--no-tags", "--refmap=", self.url, MAIN)
        tip = self.git("rev-parse", "FETCH_HEAD").strip()
        if previous and not self.ancestor(previous, tip):
            raise StoreError("remote history was rewritten, refusing to sync")
        validate_tree(self, tip)
        self.validate_notes(tip)
        self.git("update-ref", UPSTREAM, tip, previous or "")
        return tip

    def validate_notes(self, ref: str) -> None:
        for name in paths(
            self.git("ls-tree", "--name-only", "-r", "-z", ref, "--", self.prefix)
        ):
            if Path(name).stem in okf.RESERVED:
                continue
            text = self.git("show", f"{ref}:{name}")
            okf.parse(text)
            okf.check_markers(text)

    def last_modified(self, name: str) -> str:
        return self.git(
            "log", "-1", "--format=%cI", "HEAD", "--", self.prefix + name + ".md"
        ).strip()

    def unmerged(self) -> set[str]:
        return self.ids(paths(self.git("diff", "--name-only", "-z", "--diff-filter=U")))

    def verify_checkout(self) -> None:
        if busy(self.path):
            raise StoreError(
                "finish or abort the Git operation in the memory clone first"
            )
        if self.git("symbolic-ref", "HEAD").strip() != MAIN:
            raise StoreError("memory clone must be on main")
        if (
            self.git("config", "--local", "--get", "remote.origin.url").strip()
            != self.url
        ):
            raise StoreError("memory origin changed")
        if self.git("rev-parse", "--show-toplevel").strip() != str(self.path):
            raise StoreError("unexpected memory checkout")

    def ids(self, names: set[str]) -> set[str]:
        result = set()
        for name in names:
            match = CONCEPT.fullmatch(name)
            if not match or match[1] != self.key or match[2] in okf.RESERVED:
                raise StoreError("refusing to publish files outside the linked project")
            result.add(match[2])
        return result

    def untracked(self) -> set[str]:
        # A global excludesFile must never silently discard a local concept.
        return paths(self.git("ls-files", "--others", "-z")) - {
            self.prefix + "index.md"
        }

    def dirty(self) -> set[str]:
        return (
            paths(self.git("diff", "--no-renames", "--name-only", "-z", "HEAD"))
            | self.untracked()
        )

    def outgoing(self) -> list[str]:
        upstream = self.upstream()
        args = ["--not", upstream] if upstream else []
        return self.git("rev-list", "HEAD", *args).splitlines()

    def pending(self) -> set[str]:
        names = self.dirty()
        for commit in self.outgoing():
            if len(self.git("rev-list", "--parents", "-1", commit).split()) > 2:
                raise StoreError("unexpected merge commit in unpublished history")
            changed = paths(
                self.git(
                    "diff-tree",
                    "--root",
                    "--no-commit-id",
                    "-r",
                    "-z",
                    "--name-only",
                    "--no-renames",
                    commit,
                )
            )
            self.ids(changed)
            names.update(changed)
        return self.ids(names)

    def commit(self, *, initial: bool = False) -> None:
        """Leave foreign files and user-staged work untouched."""
        if not initial and not self.folder.is_dir():
            raise StoreError(
                "missing linked project directory, restore it before syncing"
            )
        notes = okf.concepts(self.folder)
        okf.lines_for(notes)
        for text in notes.values():
            okf.check_markers(text)
        if self.git("diff", "--cached", "--name-only", "-z"):
            raise StoreError("finish the staged changes in the memory clone first")
        names = self.untracked() if initial else self.dirty()
        self.ids(names)
        if names:
            self.git("add", "--force", "--", *sorted(names))
            self.git("commit", "--quiet", "-m", f"chore(memory): update {self.key}")
        elif initial:
            self.git(
                "commit",
                "--quiet",
                "--allow-empty",
                "-m",
                "chore(memory): initialise memory repository",
            )

    def changes(self, commits: str, kind: str = "AMD") -> set[str]:
        changed = paths(
            self.git(
                "log",
                "--format=",
                "--name-only",
                "--no-renames",
                f"--diff-filter={kind}",
                "-z",
                commits,
                "--",
                self.prefix,
            )
        )
        return {
            Path(name).stem for name in changed if Path(name).stem not in okf.RESERVED
        }

    def integrate(self, tip: str) -> None:
        marker = notice(self.path)
        if self.ancestor(tip, "HEAD"):
            return
        # Git stops at the first conflict and abort restores the whole
        # checkout, including files already removed by a peer.
        pending = self.pending()
        incoming = f"HEAD..{tip}"
        deleted = self.changes(incoming, "D") & set(okf.concepts(self.folder))
        if deleted:
            live = paths(
                self.git("ls-tree", "--name-only", "-r", "-z", tip, "--", self.prefix)
            )
            deleted -= {Path(name).stem for name in live}
        potential = deleted | (pending & self.changes(incoming))
        if deleted and deleted & self.changes(f"{tip}..HEAD", "A"):
            self.record_conflicts(tip, potential)
            raise StoreError(
                "conflict: upstream removed an independently added memory. Review local commits with git rebase -i origin/main before publishing"
            )
        if conflicts(self.path):
            upstream = json.loads(read(marker))["upstream"]
            if not self.ancestor(upstream, "HEAD"):
                self.record_conflicts(tip, potential)
                raise StoreError(
                    "unresolved conflicts, run git rebase --reapply-cherry-picks origin/main in the memory clone"
                )
        try:
            self.git(
                "rebase",
                "--merge",
                "-Xno-renames",
                "--reapply-cherry-picks",
                "--no-autostash",
                "--no-fork-point",
                "--no-update-refs",
                UPSTREAM,
            )
        except StoreError as exc:
            names = self.unmerged()
            if not names or not busy(self.path):
                raise
            ids = self.record_conflicts(tip, names | potential)
            self.git("rebase", "--abort")
            raise StoreError(
                f"conflicting memories: {', '.join(ids)}. Run git rebase --reapply-cherry-picks origin/main in {self.path}"
            ) from exc

    def record_conflicts(self, tip: str, names: set[str]) -> list[str]:
        marker = notice(self.path)
        ids = sorted(names | conflicts(self.path))
        write(
            marker,
            json.dumps({"upstream": tip, "ids": ids}) + "\n",
            expected=read(marker) if marker.exists() else None,
        )
        return ids

    def publish(self) -> None:
        head = self.git("rev-parse", "HEAD").strip()
        upstream = self.upstream()
        if upstream == head:
            notice(self.path).unlink(missing_ok=True)
            return
        if upstream and not self.ancestor(upstream, head):
            raise StoreError("integrate origin/main before publishing")
        for commit in self.outgoing():
            validate_tree(self, commit)
            self.validate_notes(commit)
        self.pending()
        if self.dirty():
            raise StoreError("manual edits during sync, review before retrying")
        self.git("push", "--quiet", self.url, f"{head}:{MAIN}")
        # Git 2.56+ can update origin/main even when pushing by URL.
        # Otherwise advance it only if it still matches our original tip.
        if self.upstream() != head:
            self.git("update-ref", UPSTREAM, head, upstream or "")
        notice(self.path).unlink(missing_ok=True)
