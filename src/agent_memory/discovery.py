"""Bounded startup context and explicit, read-only inspection."""

import json
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

from . import okf
from .clone import Clone
from .files import StoreError, read


def budget(value: str) -> int:
    size = int(value)
    if size < 4:
        raise StoreError("discovery budget must be at least 4 bytes")
    return size


def json_line(data: dict) -> bytes:
    """Count and emit the same UTF-8 bytes, escaping undecodable path bytes."""
    return (json.dumps(data, ensure_ascii=False) + "\n").encode(
        "utf-8", errors="backslashreplace"
    )


def bounded(scopes: dict, size: int) -> dict:
    """Keep pointers for both scopes first, then prefer complete project listings."""

    def fits(data: dict) -> bool:
        return len(json_line(data)) <= size

    result: dict = {}
    # Reserve both counts before upgrading either scope to a hint or index.
    for scope in ("project", "global"):
        if scope in scopes:
            count = {"count": len(scopes[scope]["entries"].splitlines())}
            if fits({**result, scope: count}):
                result[scope] = count
    for scope, value in result.items():
        hint = {"hint": f"agent-memory list --scope {scope} --limit 10"}
        if fits({**result, scope: value | hint}):
            value.update(hint)
    for scope, value in result.items():
        if fits({**result, scope: scopes[scope]}):
            result[scope] = scopes[scope]
        elif "index" in scopes[scope]:
            pointer = {"index": scopes[scope]["index"]}
            if fits({**result, scope: value | pointer}):
                value.update(pointer)
    return result


def stale(value: object) -> bool | None:
    if value is None:
        return None
    try:
        date = datetime.fromisoformat(str(value))
    except ValueError:
        return True
    if date.tzinfo is None:
        date = date.replace(tzinfo=UTC)
    return date <= datetime.now(UTC)


def audit(
    folder: Path,
    scope: str,
    mode: str,
    size: int,
    *,
    repo: Clone | None = None,
    hidden: set[str] | None = None,
) -> dict:
    index_bytes = len(read(folder / "index.md").encode())
    notes = []
    similar = defaultdict(list)
    for name, text in sorted(okf.concepts(folder).items()):
        if hidden and name in hidden:
            continue
        meta, body = okf.parse(text)
        generated = meta.get("generated") or {}
        refs = [
            str(item.get("resource", ""))
            for item in okf.sources(meta)
            if isinstance(item, dict)
        ]
        notes.append(
            {
                "id": name,
                "type": meta["type"],
                "modified": repo.last_modified(name)
                if repo
                else str(generated.get("at", ""))
                if isinstance(generated, dict)
                else "",
                "sources": refs,
                "stale": stale(meta.get("stale_after")),
            }
        )
        similar[" ".join(body.split())].append(name)
    return {
        "scope": scope,
        "mode": mode,
        "index": None if hidden else str(folder / "index.md"),
        "index_bytes": index_bytes,
        "oversized": index_bytes > size,
        "memories": notes,
        "possible_duplicates": [ids for ids in similar.values() if len(ids) > 1],
    }
