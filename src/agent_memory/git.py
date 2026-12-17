"""Run Git in the memory repository with scoped transports and a fixed identity."""

import os
import re
import subprocess
from functools import cached_property
from pathlib import Path
from urllib.parse import urlsplit

from .files import StoreError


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


class Git:
    def __init__(self, path: Path, url: str):
        self.path = path.resolve(strict=True)
        self.url = location(url)

    @cached_property
    def protocols(self) -> str:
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
            GIT_OPTIONAL_LOCKS="0",
            GIT_NO_REPLACE_OBJECTS="1",
            GIT_EDITOR="true",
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
                    "-c",
                    "commit.gpgSign=false",
                    "-c",
                    "push.followTags=false",
                    "-c",
                    "rebase.updateRefs=false",
                    "-c",
                    "rerere.enabled=false",
                    "-c",
                    "submodule.recurse=false",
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
