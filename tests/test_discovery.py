import json

import pytest


def test_disabled_and_read_only(cli, home, add):
    cli("init", AGENT_MEMORY_MODE="disabled", status=1)
    assert not home.exists()
    cli("init")
    add()
    for env in (
        {"AGENT_MEMORY_MODE": "disabled"},
        {"AGENT_MEMORY_ROLE": "subagent"},
        {"AGENT_MEMORY_ROLE": "scheduled"},
    ):
        assert not cli("bootstrap", "--role", "primary", **env).stdout
        cli("get", "style", "--scope", "global", **env, status=1)
        add("extra", **env, status=1)
    opts = {"AGENT_MEMORY_MODE": "read-only"}
    assert "Private" in cli("get", "style", "--scope", "global", **opts).stdout
    for command in (
        ("remove", "style", "--scope", "global"),
        ("init",),
        ("reindex",),
        ("project", "init"),
    ):
        cli(*command, **opts, status=1)


@pytest.mark.parametrize("role", ["cloud", "scheduled"])
def test_unlinked_task_never_gets_local_context(cli, add, repo, role):
    cli("init")
    add()
    add("special", "project", cwd=repo)
    env = {"AGENT_MEMORY_ROLE": role, "AGENT_MEMORY_MODE": "read-write"}
    assert not cli("bootstrap", cwd=repo, **env).stdout
    cli("list", "--scope", "global", cwd=repo, **env, status=1)
    cli("list", "--scope", "project", cwd=repo, **env, status=1)


def test_discovery_budget_counts_escaped_path_bytes():
    from agent_memory.discovery import bounded, json_line

    scopes = {"global": {"entries": "café", "index": "/store\udc80/index.md"}}
    line = json_line(scopes)
    assert json.loads(line.decode("utf-8")) == scopes
    assert bounded(scopes, len(line)) == scopes
    smaller = bounded(scopes, len(line) - 1)
    assert len(json_line(smaller)) < len(line)


def test_discovery_and_audit(cli, add, home, repo):
    cli("init")
    for name in ("a", "b", "c"):
        add(name)
    add("d", "project", cwd=repo)
    cmd = ("list", "--scope", "global", "--json")
    page = json.loads(
        cli(
            *cmd,
            "--limit",
            "1",
            "--offset",
            "1",
            "--query",
            "style",
            "--type",
            "feedback",
        ).stdout
    )
    assert len(page["entries"]) == 1 and "(b.md)" in page["entries"][0]
    assert not json.loads(cli(*cmd, "--type", "reference").stdout)["entries"]
    for size in (4, 64, 128, 256, 4096):
        result = cli(
            "bootstrap", "--role", "primary", "--json", "--budget", str(size), cwd=repo
        )
        assert len(result.stdout.encode()) <= size
    path = home / "memory/global/a.md"
    path.write_text(
        path.read_text().replace(
            "type: feedback", "type: feedback\nstale_after: 2020-01-01"
        )
    )
    before = {p: p.stat().st_mtime_ns for p in home.rglob("*")}
    report = json.loads(
        cli("audit", "--scope", "global", "--json", AGENT_MEMORY_BUDGET="64").stdout
    )
    assert report["possible_duplicates"] == [["a", "b", "c"]]
    assert report["memories"][0]["stale"] and report["oversized"]
    assert all(p.stat().st_mtime_ns == mtime for p, mtime in before.items())


def test_more_space_cannot_hide_a_scope():
    from agent_memory.discovery import bounded

    scopes = {
        key: {"entries": "x" * 512, "index": "x" * 80} for key in ("global", "project")
    }
    minimum = len(json.dumps({key: {"count": 1} for key in scopes}).encode()) + 1
    for size in range(minimum, 450):
        result = bounded(scopes, size)
        assert set(result) == set(scopes)
        assert len(json.dumps(result).encode()) + 1 <= size
    assert all("hint" in item for item in bounded(scopes, 170).values())


def test_punctuation_does_not_break_discovery(cli, add):
    cli("init")
    add()
    cli("update", "style", "--scope", "global", "--description", "()")
    cli("validate")
    assert "style.md" in cli("bootstrap", "--role", "primary").stdout
