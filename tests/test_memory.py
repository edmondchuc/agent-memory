import json
import stat
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import init_project


def snapshot(home):
    return {file: file.read_bytes() for file in home.rglob("*") if file.is_file()}


def test_read_only_first_run(cli, home):
    result = cli("bootstrap", "--role", "primary", "--json")
    assert json.loads(result.stdout) == {} and "warning" in result.stderr
    cli("project", "resolve")
    cli("doctor", status=1)
    assert not home.exists()


def test_init_and_edit(cli, home, add):
    folder = init_project(cli)
    bundle = home / "memory"
    assert stat.S_IMODE(home.stat().st_mode) == 0o700
    assert 'okf_version: "0.3"' in (bundle / "index.md").read_text()
    add()
    before = snapshot(home)
    cli("init")
    add(status=1)
    assert snapshot(home) == before
    path = folder / "style.md"
    path.write_text(
        path.read_text().replace(
            "type: feedback",
            "type: feedback\nx-owner: Alice # custom\ntags: [one, two]",
        )
    )
    cli(
        "update",
        "style",
        "--body",
        "-",
        stdin="Revised\n\nParagraph\n",
    )
    text = cli("get", "style").stdout
    assert "Revised\n\nParagraph" in text and "x-owner: Alice # custom" in text
    assert "tags: [one, two]" in text
    assert "Private details" not in text
    cli("validate")
    cli("remove", "style")
    cli("reindex")
    assert not path.exists()
    assert "style" not in (folder / "index.md").read_text()
    assert all(b"Revised" not in data for data in snapshot(home).values())


def test_reindex_preserves_edits(cli, home, add):
    folder = init_project(cli)
    add()
    bundle = home / "memory"
    root = bundle / "index.md"
    root.write_text(
        root.read_text().replace("okf_version:", "title: My notes\nokf_version:")
    )
    index = folder / "index.md"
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
    init_project(cli)
    before = snapshot(home)
    add(memory_id, status=1)
    assert snapshot(home) == before


def test_symlinks_and_bad_links(cli, home, add, tmp_path):
    folder = init_project(cli)
    outside = tmp_path / "outside"
    outside.write_text("private")
    link = folder / "style.md"
    link.symlink_to(outside)
    cli("get", "style", status=1)
    cli("validate", status=1)
    add(status=1)
    assert outside.read_text() == "private"
    link.unlink()
    add()
    with link.open("a") as file:
        file.write("[no](%2e%2e/../outside)\n")
    assert "unsafe link" in cli("validate", status=1).stderr
    folder.rename(home / "old")
    folder.symlink_to(tmp_path)
    add(status=1)
    assert "private" not in cli("bootstrap", "--role", "primary").stdout
    assert not (tmp_path / "style.md").exists()


@pytest.mark.parametrize(
    "broken",
    ["no frontmatter", "---\ntype: [\n---\nabc", "---\ntype: a\ntype: b\n---\ntext"],
)
def test_invalid_concept_preserved(cli, home, add, broken):
    folder = init_project(cli)
    add()
    (folder / "style.md").write_text(broken)
    before = snapshot(home)
    cli("validate", status=1)
    cli("reindex", status=1)
    cli("update", "style", "--body", "new", status=1)
    assert snapshot(home) == before


def test_roles_and_bounded_output(cli, home, add):
    folder = init_project(cli)
    add()
    for role in ["subagent", "nested", "background", "unknown", "fork"]:
        assert cli("bootstrap", "--role", role).stdout == ""
    assert cli("bootstrap").stdout == ""
    cli("update", "style", "--description", "x" * 4096)
    before = snapshot(home)
    result = json.loads(cli("--json", "bootstrap", "--role", "primary").stdout)
    assert result["project"]["index"] == str(folder / "index.md")
    assert result["project"]["count"] == 1 and "entries" not in result["project"]
    assert snapshot(home) == before


def test_missing_registry(cli, home, add, repo):
    cli("init")
    add(cwd=repo)
    (home / "config.json").unlink()
    before = snapshot(home)
    cli("init", status=1)
    assert not cli("bootstrap", "--role", "primary", cwd=repo).stdout
    assert snapshot(home) == before


def test_concurrent_initialisation_and_writes(cli, add, repo):
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(lambda _: cli("init"), range(8)))
        list(pool.map(lambda i: add(f"note-{i}", cwd=repo), range(10)))
    cli("validate")
    assert len(cli("list", cwd=repo).stdout.splitlines()) == 10


def test_broken_index_does_not_destroy_concept(home, cli, add):
    folder = init_project(cli)
    add()
    index = folder / "index.md"
    index.write_text(index.read_text().split("<!-- agent-memory:end -->")[0])
    before = snapshot(home)
    cli("remove", "style", status=1)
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
    init_project(cli)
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

    folder = init_project(cli)
    cli(
        "add",
        "why",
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
    path = folder / "why.md"
    text = path.read_text()
    first = parse(text)[0]["generated"]["at"]
    assert first.endswith("Z") and datetime.fromisoformat(first).tzinfo
    cmd = ("update", "why")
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
    folder = init_project(cli)
    add()
    path = folder / "style.md"
    path.write_text(
        path.read_text().replace("type: feedback", f"type: feedback\nflag: {value}")
    )
    result = cli("validate", "--json", status=1)
    assert "invalid YAML" in json.loads(result.stdout)["errors"][0]


def test_control_characters_escaped_in_human_output(cli, add):
    init_project(cli)
    add()
    cli("update", "style", "--body", "hello\x1b[0m")
    result = cli("get", "style")
    assert "\x1b" not in result.stdout
    result = cli("get", "style", "--json")
    assert "hello\x1b[0m" in json.loads(result.stdout)["content"]


def test_warn_shared_store_without_chmod(cli, home):
    home.mkdir()
    home.chmod(0o755)
    assert "permissions" in cli("init").stderr
    assert stat.S_IMODE(home.stat().st_mode) == 0o755


def test_changed_index_is_not_overwritten(cli, home):
    from agent_memory import okf
    from agent_memory.files import StoreError

    folder = init_project(cli)
    update = okf.index_update(folder, folder.name, ["New entry"])
    update.path.write_text("Handwritten note")
    with pytest.raises(StoreError, match="file changed"):
        update.save()
    assert update.path.read_text() == "Handwritten note"


def test_no_project_no_memory(cli, home, add):
    cli("init")
    bundle = home / "memory"
    assert not (bundle / "global").exists()
    assert "global" not in (bundle / "index.md").read_text()
    before = snapshot(home)
    assert json.loads(cli("bootstrap", "--role", "primary", "--json").stdout) == {}
    for args in (
        ("list",),
        ("audit",),
        ("get", "style"),
        ("remove", "style"),
        ("update", "style", "--body", "new"),
    ):
        assert "unregistered project" in cli(*args, status=1).stderr
    assert "unregistered project" in add(status=1).stderr
    assert snapshot(home) == before


@pytest.mark.parametrize("scope", ["global", "project"])
def test_scope_flag_is_rejected_before_store_access(cli, add, home, scope):
    init_project(cli)
    add()
    before = snapshot(home)
    for args in (
        ("list",),
        ("audit",),
        ("get", "style"),
        ("remove", "style"),
        ("update", "style", "--body", "personal"),
        (
            "add",
            "secret",
            "--type",
            "user",
            "--title",
            "Personal",
            "--description",
            "Mine",
            "--body",
            "private",
        ),
    ):
        assert "--scope" in cli(*args, "--scope", scope, status=2).stderr
    assert snapshot(home) == before


def test_global_directory_is_unregistered_and_never_discovered(cli, home, add):
    folder = init_project(cli)
    add()
    bundle = home / "memory"
    root = bundle / "index.md"
    root.write_text(
        root.read_text().replace(
            "- [Projects]", "- [Global](global/index.md)\n- [Projects]"
        )
        + "Keep these handwritten notes.\n"
    )
    old = bundle / "global"
    old.mkdir()
    (old / "index.md").write_text(
        "# global\n<!-- agent-memory:start -->\n- [Personal](style.md) — local only\n<!-- agent-memory:end -->\n"
    )
    (old / "style.md").write_text(
        (folder / "style.md").read_text().replace("Private details", "Personal")
    )
    (old / "broken.md").write_bytes(b"\xff")
    legacy = snapshot(old)
    before = snapshot(home)
    data = json.loads(cli("bootstrap", "--role", "primary", "--json").stdout)
    assert set(data) == {"project"}
    assert "Personal" not in data["project"]["entries"]
    assert "Private details" in cli("get", "style").stdout
    assert snapshot(home) == before
    assert "unregistered directory" in cli("doctor", status=1).stderr
    cli("init")
    cli("reindex")
    assert "global/index.md" not in root.read_text()
    assert "Keep these handwritten notes." in root.read_text()
    assert snapshot(old) == legacy
    assert "Personal" not in cli("audit", "--json").stdout
    assert "unregistered directory" in cli("validate", status=1).stderr
    old.rename(home / "archived")
    cli("doctor")
