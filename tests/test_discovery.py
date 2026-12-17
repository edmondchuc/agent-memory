import json

import pytest
from conftest import init_project


def test_disabled_and_read_only(cli, home, add):
    cli("init", AGENT_MEMORY_MODE="disabled", status=1)
    assert not home.exists()
    init_project(cli)
    add()
    for env in (
        {"AGENT_MEMORY_MODE": "disabled"},
        {"AGENT_MEMORY_ROLE": "subagent"},
        {"AGENT_MEMORY_ROLE": "scheduled"},
    ):
        assert not cli("bootstrap", "--role", "primary", **env).stdout
        cli("get", "style", **env, status=1)
        add("extra", **env, status=1)
    opts = {"AGENT_MEMORY_MODE": "read-only"}
    assert "Private" in cli("get", "style", **opts).stdout
    for command in (
        ("remove", "style"),
        ("init",),
        ("reindex",),
        ("project", "init"),
    ):
        cli(*command, **opts, status=1)


@pytest.mark.parametrize("role", ["cloud", "scheduled"])
def test_unlinked_task_never_gets_local_context(cli, add, repo, role):
    cli("init")
    add("special", cwd=repo)
    env = {"AGENT_MEMORY_ROLE": role, "AGENT_MEMORY_MODE": "read-write"}
    assert not cli("bootstrap", cwd=repo, **env).stdout
    cli("list", cwd=repo, **env, status=1)


def test_discovery_budget_counts_escaped_path_bytes():
    from agent_memory.discovery import bounded, json_line

    preview = {"entries": "café", "index": "/store\udc80/index.md"}
    expected = {"project": preview}
    line = json_line(expected)
    assert json.loads(line.decode("utf-8")) == expected
    assert bounded(preview, len(line)) == expected
    listing = {"project": {"entries": preview["entries"]}}
    minimum = len(json_line(listing))
    assert bounded(preview, minimum) == listing
    assert "entries" not in bounded(preview, minimum - 1).get("project", {})


def test_discovery_and_audit(cli, add, home, repo):
    folder = init_project(cli)
    for name in ("a", "b", "c"):
        add(name)
    add("d", cwd=repo)
    cmd = ("list", "--json")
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
    path = folder / "a.md"
    path.write_text(
        path.read_text().replace(
            "type: feedback", "type: feedback\nstale_after: 2020-01-01"
        )
    )
    before = {p: p.stat().st_mtime_ns for p in home.rglob("*")}
    report = json.loads(cli("audit", "--json", AGENT_MEMORY_BUDGET="64").stdout)
    assert "scope" not in report
    assert report["possible_duplicates"] == [["a", "b", "c"]]
    assert report["memories"][0]["stale"] and report["oversized"]
    assert all(p.stat().st_mtime_ns == mtime for p, mtime in before.items())


def test_budget_preserves_project_count_and_paging_hint():
    from agent_memory.discovery import bounded, json_line

    preview = {"entries": "x" * 512, "index": "x" * 80}
    minimum = len(json_line({"project": {"count": 1}}))
    assert bounded(preview, minimum - 1) == {}
    for size in range(minimum, 450):
        result = bounded(preview, size)
        assert result["project"]["count"] == 1
        assert len(json_line(result)) <= size
    assert (
        bounded(preview, 100)["project"]["hint"]
        == "Page with list --limit 10 using the same --cwd and --home"
    )


def test_punctuation_does_not_break_discovery(cli, add):
    init_project(cli)
    add()
    cli("update", "style", "--description", "()")
    cli("validate")
    assert "style.md" in cli("bootstrap", "--role", "primary").stdout
