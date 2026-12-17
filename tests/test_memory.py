import json
import stat
from concurrent.futures import ThreadPoolExecutor

import pytest


def snapshot(home):
    return {file: file.read_bytes() for file in home.rglob("*") if file.is_file()}


def test_read_only_first_run(cli, home):
    result = cli("bootstrap", "--role", "primary", "--json")
    assert json.loads(result.stdout) == {} and "warning" in result.stderr
    cli("project", "resolve")
    cli("doctor", status=1)
    assert not home.exists()


def test_init_and_edit(cli, home, add):
    cli("init")
    bundle = home / "memory"
    scope = bundle / "global"
    assert stat.S_IMODE(home.stat().st_mode) == 0o700
    assert 'okf_version: "0.3"' in (bundle / "index.md").read_text()
    add()
    before = snapshot(home)
    cli("init")
    add(status=1)
    assert snapshot(home) == before
    path = scope / "style.md"
    path.write_text(
        path.read_text().replace(
            "type: feedback",
            "type: feedback\nx-owner: Alice # custom\ntags: [one, two]",
        )
    )
    cli(
        "update",
        "--scope",
        "global",
        "style",
        "--body",
        "-",
        stdin="Revised\n\nParagraph\n",
    )
    text = cli("get", "--scope", "global", "style").stdout
    assert "Revised\n\nParagraph" in text and "x-owner: Alice # custom" in text
    assert "tags: [one, two]" in text
    assert "Private details" not in text
    cli("validate")
    cli("remove", "--scope", "global", "style")
    cli("reindex")
    assert not path.exists()
    assert "style" not in (scope / "index.md").read_text()
    assert all(b"Revised" not in data for data in snapshot(home).values())


def test_reindex_preserves_edits(cli, home, add):
    cli("init")
    add()
    bundle = home / "memory"
    root = bundle / "index.md"
    root.write_text(
        root.read_text().replace("okf_version:", "title: My notes\nokf_version:")
    )
    index = bundle / "global/index.md"
    index.write_text(
        index.read_text().replace("Code style", "Edited") + "Custom notes\n"
    )
    cli("validate", status=1)
    cli("reindex")
    cli("validate")
    assert "Custom notes" in index.read_text() and "Code style" in index.read_text()
    assert "title: My notes" in root.read_text()
    before = snapshot(home)
    cli("reindex")
    assert snapshot(home) == before


@pytest.mark.parametrize(
    "memory_id", ["../outside", "index", "log", "/absolute", "foo.md", ".", "a/b"]
)
def test_reject_unsafe_names(memory_id, cli, add, home):
    cli("init")
    before = snapshot(home)
    add(memory_id, status=1)
    assert snapshot(home) == before


def test_symlinks_and_bad_links(cli, home, add, tmp_path):
    cli("init")
    outside = tmp_path / "outside"
    outside.write_text("private")
    scope = home / "memory/global"
    link = scope / "style.md"
    link.symlink_to(outside)
    cli("get", "style", "--scope", "global", status=1)
    cli("validate", status=1)
    add(status=1)
    assert outside.read_text() == "private"
    link.unlink()
    add()
    with link.open("a") as file:
        file.write("[no](%2e%2e/../outside)\n")
    assert "unsafe link" in cli("validate", status=1).stderr
    scope.rename(home / "old")
    scope.symlink_to(tmp_path)
    add(status=1)
    assert "private" not in cli("bootstrap", "--role", "primary").stdout
    assert not (tmp_path / "style.md").exists()


@pytest.mark.parametrize(
    "broken",
    ["no frontmatter", "---\ntype: [\n---\nabc", "---\ntype: a\ntype: b\n---\ntext"],
)
def test_invalid_concept_preserved(cli, home, add, broken):
    cli("init")
    add()
    (home / "memory/global/style.md").write_text(broken)
    before = snapshot(home)
    cli("validate", status=1)
    cli("reindex", status=1)
    cli("update", "style", "--scope", "global", "--body", "new", status=1)
    assert snapshot(home) == before


def test_roles_and_bounded_output(cli, home, add):
    cli("init")
    add()
    for role in ["subagent", "nested", "background", "unknown", "fork"]:
        assert cli("bootstrap", "--role", role).stdout == ""
    assert cli("bootstrap").stdout == ""
    cli("update", "--scope", "global", "style", "--description", "x" * 4096)
    before = snapshot(home)
    result = json.loads(cli("--json", "bootstrap", "--role", "primary").stdout)
    assert result["global"]["index"] == str(home / "memory/global/index.md")
    assert result["global"]["count"] == 1 and "entries" not in result["global"]
    assert snapshot(home) == before


def test_missing_registry(cli, home, add, repo):
    cli("init")
    add(scope="project", cwd=repo)
    (home / "config.json").unlink()
    before = snapshot(home)
    cli("init", status=1)
    assert not cli("bootstrap", "--role", "primary", cwd=repo).stdout
    assert snapshot(home) == before


def test_concurrent_initialisation_and_writes(cli, add, repo):
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(lambda _: cli("init"), range(8)))
        list(pool.map(lambda i: add(f"note-{i}", "project", cwd=repo), range(10)))
    cli("validate")
    assert len(cli("list", "--scope", "project", cwd=repo).stdout.splitlines()) == 10


def test_broken_index_does_not_destroy_concept(home, cli, add):
    cli("init")
    add()
    index = home / "memory/global/index.md"
    index.write_text(index.read_text().split("<!-- agent-memory:end -->")[0])
    before = snapshot(home)
    cli("remove", "--scope", "global", "style", status=1)
    cli("reindex", status=1)
    assert "warning" in cli("bootstrap", "--role", "primary").stderr
    assert snapshot(home) == before


def test_failed_replace_does_not_truncate(tmp_path, monkeypatch):
    from agent_memory import files

    path = tmp_path / "index.md"
    path.write_text("original")

    def fail(*args):
        raise OSError("write interrupted")

    monkeypatch.setattr(files.os, "replace", fail)
    with pytest.raises(OSError, match="interrupted"):
        files.write(path, "updated", expected="original")
    assert snapshot(tmp_path) == {path: b"original"}


def test_invalid_registry_fails_closed(cli, home, add):
    cli("init")
    add()
    (home / "config.json").write_text('{"projects": []}')
    before = snapshot(home)
    result = cli("bootstrap", "--role", "primary")
    assert result.stdout == "" and "warning" in result.stderr
    cli("init", status=1)
    cli("doctor", status=1)
    assert snapshot(home) == before


def test_doctor_reports_only_runtime_and_store_health(cli, tmp_path, home):
    import shutil
    import sys

    custom = tmp_path / "separate"
    cli("--home", custom, "init")
    before = snapshot(custom)
    result = cli("doctor", "--home", custom, "--json", AGENT_MEMORY_MODE="read-only")
    assert json.loads(result.stdout) == {
        "home": str(custom),
        "python": sys.version.split()[0],
        "git": shutil.which("git"),
        "mode": "read-only",
        "errors": [],
    }
    assert not home.exists()
    assert snapshot(custom) == before


def test_doctor_works_without_git_or_a_user_home(cli, tmp_path):
    cli("init")
    missing = tmp_path / "no-user-home"
    info = json.loads(cli("doctor", "--json", HOME=str(missing), PATH="").stdout)
    assert info["git"] is None
    assert not info["errors"]
    assert not missing.exists()


def test_unresolvable_memory_home(cli, tmp_path):
    # An undecodable filesystem byte must round-trip through UTF-8 JSON.
    invalid = "~agent-memory-missing-user-" + "x" * 80 + "/store\udc80"
    env = {"AGENT_MEMORY_HOME": invalid}
    result = cli("doctor", "--json", status=1, **env)
    info = json.loads(result.stdout)
    assert set(info) == {"home", "python", "git", "mode", "errors"}
    assert info["home"] == invalid
    assert info["errors"]
    result = cli("bootstrap", "--role", "primary", "--json", **env)
    assert json.loads(result.stdout) == {} and "warning" in result.stderr
    cli("init", status=1, **env)
    assert not list(tmp_path.iterdir())


def test_doctor_does_not_probe_user_settings(cli, home, tmp_path, monkeypatch, capsys):
    import builtins
    import io
    import os
    import sys
    from pathlib import Path

    from agent_memory.cli import main

    cli("init")
    user_home = tmp_path / "user"
    user_home.mkdir()
    monkeypatch.setattr(os, "environ", {"HOME": str(user_home), "PATH": ""})
    monkeypatch.setattr(
        sys, "argv", ["agent-memory", "doctor", "--home", str(home), "--json"]
    )

    def guard(operation):
        def check(*args, **kwargs):
            path = args[0] if args else kwargs.get("path", kwargs.get("file"))
            if path is not None and not isinstance(path, int):
                assert not Path(os.fsdecode(path)).is_relative_to(user_home), path
            return operation(*args, **kwargs)

        return check

    # Catch metadata probes and reads through both pathlib and string paths.
    for module, name in (
        (os, "stat"),
        (os, "lstat"),
        (os, "access"),
        (os, "listdir"),
        (os, "scandir"),
        (os, "open"),
        (io, "open"),
        (builtins, "open"),
    ):
        monkeypatch.setattr(module, name, guard(getattr(module, name)))
    assert main() == 0
    assert json.loads(capsys.readouterr().out)["errors"] == []


def test_provenance_and_substantive_updates(cli, home):
    from datetime import datetime

    from agent_memory.okf import parse

    cli("init")
    cli(
        "add",
        "why",
        "--scope",
        "global",
        "--type",
        "feedback",
        "--title",
        "Why",
        "--description",
        "Rationale",
        "--body",
        "Keep this",
        "--source",
        "User correction",
    )
    path = home / "memory/global/why.md"
    text = path.read_text()
    first = parse(text)[0]["generated"]["at"]
    assert first.endswith("Z") and datetime.fromisoformat(first).tzinfo
    cmd = ("update", "why", "--scope", "global")
    cli(*cmd, "--source", "User correction", "--body", "Keep this")
    assert path.read_text() == text
    cli(*cmd, "--source", "https://example.org/review", "--title", "New")
    meta = parse(path.read_text())[0]
    assert meta["generated"]["at"] > first
    assert [source["resource"] for source in meta["sources"]] == [
        "User correction",
        "https://example.org/review",
    ]
    before = snapshot(home)
    cli("reindex")
    assert snapshot(home) == before


@pytest.mark.parametrize("value", ["!!bool maybe", "!!omap [{a: b}, {a: c}]"])
def test_invalid_tagged_scalar_returns_json(cli, home, add, value):
    cli("init")
    add()
    path = home / "memory/global/style.md"
    path.write_text(
        path.read_text().replace("type: feedback", f"type: feedback\nflag: {value}")
    )
    result = cli("validate", "--json", status=1)
    assert "invalid YAML" in json.loads(result.stdout)["errors"][0]


def test_control_characters_escaped_in_human_output(cli, add):
    cli("init")
    add()
    cli("update", "style", "--scope", "global", "--body", "hello\x1b[0m")
    result = cli("get", "style", "--scope", "global")
    assert "\x1b" not in result.stdout
    result = cli("get", "style", "--scope", "global", "--json")
    assert "hello\x1b[0m" in json.loads(result.stdout)["content"]


def test_warn_shared_store_without_chmod(cli, home):
    home.mkdir()
    home.chmod(0o755)
    assert "permissions" in cli("init").stderr
    assert stat.S_IMODE(home.stat().st_mode) == 0o755


def test_changed_index_is_not_overwritten(cli, home):
    from agent_memory import okf
    from agent_memory.files import StoreError

    cli("init")
    update = okf.index_update(home / "memory/global", "global", ["New entry"])
    update.path.write_text("Handwritten note")
    with pytest.raises(StoreError, match="file changed"):
        update.save()
    assert update.path.read_text() == "Handwritten note"
