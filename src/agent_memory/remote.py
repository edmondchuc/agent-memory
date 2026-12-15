"""Read and publish Git trees without checking out remote files or touching source Git."""

import os
import re
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from . import okf
from .files import StoreError
from .merge import Snapshot


def location(value: str) -> str:
    """Accept ordinary file, SSH and HTTPS remotes, without embedded secrets."""
    if not value or value.startswith("-") or any(c in value for c in "\r\n\0"):
        raise StoreError("invalid memory remote")
    if "://" in value:
        url = urlsplit(value)
        if (
            url.scheme not in ("file", "ssh", "https")
            or url.password is not None
            or (url.scheme == "https" and url.username is not None)
            or url.query
            or url.fragment
        ):
            raise StoreError("use a file, SSH or HTTPS remote without credentials")
        return value
    if re.fullmatch(r"(?:[\w.-]+@)?[\w.-]+:[^:]+", value):
        return value
    return str(Path(value).expanduser().resolve())


def project_key(value: str) -> str:
    if not re.fullmatch("[a-z0-9][a-z0-9_-]{0,119}", value):
        raise StoreError("invalid remote project ID")
    return value


class Rejected(StoreError):
    """A push failed, possibly because another task updated main."""


class Remote:
    def __init__(self, path: Path, url: str, key: str):
        self.path = path.resolve(strict=True)
        self.url = location(url)
        self.key = project_key(key)
        self.prefix = "projects/" + self.key + "/"
        self.git("init", "--bare", "--initial-branch=main", "--quiet")
        self.protocols = self._protocols()
        self.parent = ""
        heads = self.git("ls-remote", "--heads", self.url)
        if heads:
            if not any(
                line.endswith("\trefs/heads/main") for line in heads.splitlines()
            ):
                raise StoreError("memory repository has no main branch")
            self.git(
                "fetch",
                "--quiet",
                "--no-tags",
                "--depth=1",
                self.url,
                "refs/heads/main",
            )
            self.parent = self.git("rev-parse", "FETCH_HEAD").strip()
            self.git("read-tree", self.parent)
        else:
            self.git("read-tree", "--empty")
        self.root = self.tree("")
        self.projects = self.tree("projects") if "projects" in self.root else {}
        if "index.md" in self.root:
            root = self.blob(self.root, "index.md")
            okf.build_index(root, "Agent memory", [], root=True)
        self.files = (
            self.tree("projects/" + self.key) if self.key in self.projects else {}
        )
        self.notes = {}
        for file in self.files:
            if file in ("index.md", "log.md"):
                continue
            if not file.endswith(".md"):
                raise StoreError("unexpected file in remote project")
            name = file[:-3]
            okf.concept_path(self.path, name)
            text = self.blob(self.files, file)
            okf.parse(text)
            self.notes[name] = text
        self.index = self.optional(self.files, "index.md")
        # Validate the managed boundaries even on a pull with no local changes.
        okf.build_index(self.index, self.key, okf.lines_for(self.notes))

    def _protocols(self) -> str:
        # URL rewrites can select a different transport. Git's environment
        # allowlist replaces configured policy, so intersect it first.
        supported = {"file", "https", "ssh"}
        if "GIT_ALLOW_PROTOCOL" in os.environ:
            return ":".join(
                sorted(
                    supported.intersection(os.environ["GIT_ALLOW_PROTOCOL"].split(":"))
                )
            )

        def policy(key: str, default: str) -> str:
            return (
                self.git("config", "--default", default, "--get", key).strip().lower()
            )

        default = policy("protocol.allow", "")
        from_user = os.getenv("GIT_PROTOCOL_FROM_USER", "1").lower() in (
            "true",
            "yes",
            "on",
            "1",
        )
        allowed = []
        for name in sorted(supported):
            fallback = default or ("user" if name == "file" else "always")
            rule = policy(f"protocol.{name}.allow", fallback)
            if rule == "always" or (rule == "user" and from_user):
                allowed.append(name)
        return ":".join(allowed)

    def git(self, *args: str, stdin: str = "") -> str:
        env = os.environ.copy()
        for key in (
            "GIT_DIR",
            "GIT_COMMON_DIR",
            "GIT_WORK_TREE",
            "GIT_INDEX_FILE",
            "GIT_OBJECT_DIRECTORY",
            "GIT_ALTERNATE_OBJECT_DIRECTORIES",
            "GIT_NAMESPACE",
            "GIT_QUARANTINE_PATH",
        ):
            env.pop(key, None)
        if args[0] in ("ls-remote", "fetch", "push"):
            env["GIT_ALLOW_PROTOCOL"] = self.protocols
        env.update(
            GIT_TERMINAL_PROMPT="0",
            GIT_AUTHOR_NAME="agent-memory",
            GIT_AUTHOR_EMAIL="agent-memory@localhost",
            GIT_COMMITTER_NAME="agent-memory",
            GIT_COMMITTER_EMAIL="agent-memory@localhost",
        )
        try:
            result = subprocess.run(
                [
                    "git",
                    "-c",
                    "core.hooksPath=/dev/null",
                    *args,
                ],
                cwd=self.path,
                env=env,
                capture_output=True,
                input=stdin.encode(),
                timeout=30,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise StoreError(f"Git {args[0]} unavailable or timed out") from exc
        if result.returncode:
            # Avoid echoing URLs or helper output into the model context.
            error = Rejected if args[0] == "push" else StoreError
            raise error(
                f"Git {args[0]} failed (exit {result.returncode}). Check access to the memory repository."
            )
        return result.stdout.decode()

    def tree(self, directory: str) -> dict[str, tuple[str, str]]:
        if not self.parent:
            return {}
        tree = self.parent + ":" + directory if directory else self.parent
        entries = {}
        for row in self.git("ls-tree", "-z", tree).split("\0"):
            if not row:
                continue
            header, name = row.split("\t", 1)
            mode, _, oid = header.split()
            if mode not in ("040000", "100644", "100755"):
                raise StoreError("unsupported remote symlink or submodule")
            entries[name] = (mode, oid)
        return entries

    def blob(self, tree: dict, name: str) -> str:
        mode, oid = tree[name]
        if mode != "100644":
            raise StoreError("expected plain Markdown in memory repository")
        return self.git("cat-file", "blob", oid)

    def optional(self, tree: dict, name: str) -> str | None:
        return self.blob(tree, name) if name in tree else None

    def contains(self, revision: str) -> bool:
        """Verify ancestry against the fetched tip, including after a lost push reply."""
        if not self.parent:
            return False
        if self.parent == revision:
            return True
        header = self.git("cat-file", "commit", self.parent).partition("\n\n")[0]
        if f"parent {revision}" in header.splitlines():
            return True
        if (self.path / "shallow").exists():
            self.git(
                "fetch",
                "--quiet",
                "--no-tags",
                "--unshallow",
                self.url,
                "refs/heads/main",
            )
        return revision in self.git("rev-list", self.parent).splitlines()

    def prepare(self, notes: Snapshot) -> str:
        changes = {
            self.prefix + name + ".md": text
            for name, text in notes.items()
            if self.notes.get(name) != text
        }
        removed = self.notes.keys() - notes.keys()

        def index(path, old, heading, lines, root=False):
            new = okf.build_index(old, heading, lines, root=root)
            if new != old:
                changes[path] = new

        index(self.prefix + "index.md", self.index, self.key, okf.lines_for(notes))
        keys = {
            project_key(name)
            for name, (mode, _) in self.projects.items()
            if mode == "040000"
        }
        keys.add(self.key)
        index(
            "projects/index.md",
            self.optional(self.projects, "index.md"),
            "Projects",
            [f"- [{key}]({key}/index.md)" for key in sorted(keys)],
        )
        index(
            "index.md",
            self.optional(self.root, "index.md"),
            "Agent memory",
            ["- [Projects](projects/index.md)"],
            True,
        )
        if not changes and not removed:
            return self.parent
        records = []
        for name in sorted(removed):
            records.append(f"0 {'0' * 40}\t{self.prefix}{name}.md\n")
        for file, text in sorted(changes.items()):
            oid = self.git("hash-object", "-w", "--stdin", stdin=text).strip()
            records.append(f"100644 {oid}\t{file}\n")
        self.git("update-index", "--index-info", stdin="".join(records))
        tree = self.git("write-tree").strip()
        parents = ["-p", self.parent] if self.parent else []
        commit = self.git(
            "commit-tree", tree, *parents, stdin=f"chore(memory): sync {self.key}\n"
        ).strip()
        return commit

    def push(self, commit: str) -> None:
        if commit != self.parent:
            self.git("push", "--quiet", self.url, commit + ":refs/heads/main")

    def publish(self, notes: Snapshot) -> str:
        commit = self.prepare(notes)
        self.push(commit)
        return commit
