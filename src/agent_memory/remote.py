from pathlib import Path

from . import okf
from .files import StoreError
from .git import Git, project_key
from .merge import Snapshot


class Remote(Git):
    def __init__(self, path: Path, url: str, key: str):
        super().__init__(path, url)
        self.key = project_key(key)
        self.prefix = "projects/" + self.key + "/"
        self.git("init", "--bare", "--initial-branch=main", "--quiet")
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
