from agent_memory.merge import fingerprints, reconcile
from agent_memory.okf import revise


def test_reconcile_independent_writes_and_deletions():
    base = fingerprints(
        {"old": "original", "remote-delete": "abc", "local-delete": "old"}
    )
    merged = reconcile(
        base,
        {"old": "modified", "remote-delete": "abc", "a": "first"},
        {"old": "original", "local-delete": "old", "b": "second"},
    )
    assert (
        merged.local
        == merged.remote
        == {"a": "first", "b": "second", "old": "modified"}
    )
    assert not merged.conflicts and not merged.deletions


def test_deletions_win_in_both_directions():
    merged = reconcile(
        fingerprints({"a": "before", "b": "before"}), {"a": "updated"}, {"b": "updated"}
    )
    assert merged.local == merged.remote == {}
    assert merged.deletions == ["a", "b"]


def test_same_id_deduplication_preserves_conflicts():
    fields = {"type": "project", "title": "Fact", "description": "Why"}

    def note(body):
        return revise({}, "", fields, body, [])

    local = {"a": note("same"), "b": note("ours")}
    remote = {"a": note("same"), "b": note("theirs")}
    merged = reconcile({}, local, remote)
    assert merged.local["a"] == remote["a"]
    assert merged.local["b"] == local["b"]
    assert merged.remote == remote
    assert set(merged.conflicts) == {"b"}
