"""Three-way reconciliation of one project's concept files."""

import hashlib
from dataclasses import dataclass

from . import okf

type Snapshot = dict[str, str]


def digest(text: str | None) -> str | None:
    return hashlib.sha256(text.encode()).hexdigest() if text is not None else None


def fingerprints(notes: Snapshot) -> dict:
    return {key: digest(text) for key, text in notes.items()}


def comparable(text: str) -> str:
    """Concurrent identical writes can differ only in the CLI edit time."""
    meta, body = okf.parse(text)
    generated = meta.get("generated")
    if isinstance(generated, dict) and generated.get("by") == "process:agent-memory":
        generated.pop("at", None)
    return okf.render(meta, body)


@dataclass
class Merge:
    local: Snapshot
    remote: Snapshot
    conflicts: dict[str, str | None]
    deletions: list[str]


def reconcile(base: dict, local: Snapshot, remote: Snapshot) -> Merge:
    result = Merge(local.copy(), remote.copy(), {}, [])
    for name in sorted(local.keys() | remote.keys()):
        ours, theirs = local.get(name), remote.get(name)
        if ours == theirs:
            continue
        previous = base.get(name)
        if digest(ours) == previous:
            chosen = theirs
        elif digest(theirs) == previous:
            chosen = ours
        elif ours is None or theirs is None:
            # A concurrent edit must never bring back a forgotten concept.
            result.deletions.append(name)
            chosen = None
        elif comparable(ours) == comparable(theirs):
            chosen = theirs
        else:
            result.conflicts[name] = digest(theirs)
            continue
        for side in (result.local, result.remote):
            if chosen is None:
                side.pop(name, None)
            else:
                side[name] = chosen
    return result
