"""Local storage primitives shared by the registry and the OKF bundle."""

import fcntl
import os
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile


class StoreError(ValueError):
    """A problem with the local store or a requested operation."""


def check(path: Path) -> None:
    """Check each component, including dangling symlinks, before accessing it."""
    for part in (*reversed(path.parents), path):
        if part.is_symlink():
            raise StoreError(f"refusing symlink: {part}")
    if path.exists() and not (path.is_file() or path.is_dir()):
        raise StoreError(f"unsupported file: {path}")


def directory(path: Path) -> None:
    check(path)
    path.mkdir(mode=0o700, parents=True, exist_ok=True)


def read(path: Path) -> str:
    check(path)
    return path.read_text(encoding="utf-8")


def verify(path: Path, expected: str | None) -> None:
    check(path)
    if (read(path) if path.exists() else None) != expected:
        raise StoreError(
            f"file changed during operation, review before retrying: {path}"
        )


def remove(path: Path, expected: str) -> None:
    verify(path, expected)
    path.unlink()


def write(path: Path, text: str, *, expected: str | None) -> None:
    check(path)
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        try:
            temp.write(text.encode("utf-8"))
            temp.flush()
            os.fsync(temp.fileno())
            verify(path, expected)
            os.replace(temp.name, path)
        finally:
            Path(temp.name).unlink(missing_ok=True)


@contextmanager
def locked(home: Path) -> Generator[None]:
    """Coordinate CLI writers without creating a separate lock file."""
    check(home)
    fd = os.open(home, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)
