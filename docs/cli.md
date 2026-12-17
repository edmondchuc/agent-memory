# CLI reference

[Install the CLI](../README.md#quick-start) first. Use `agent-memory --help` to list commands or add `--help` to any command for its options.

## Select a project

Run project commands inside the checkout you want to use. Pass `--cwd PATH` to select a different working directory.

Git projects share memory across the checkout and its linked worktrees. A separate clone or a new canonical location gets its own identity. Outside Git, register a root with `agent-memory project init PATH` before saving project memories. The closest registered ancestor wins. Check the current selection with `agent-memory project resolve`.

## Save and retrieve memories

Use `global` for preferences shared by all projects. Use `project` for decisions that belong to the current checkout. In a [linked project](git-sync.md), changes are committed and offered to the remote immediately.

```sh
agent-memory add --scope project release-checks --type feedback \
  --title 'Release checks' --description 'Test installation offline.' \
  --body 'Before each release, check that the wheel installs offline.'
agent-memory list --scope project
agent-memory get --scope project release-checks
agent-memory update --scope project release-checks --title 'Offline release checks'
agent-memory get --scope project release-checks --json
```

Use `--body -` on add or update to read Markdown from stdin. Keep sensitive text out of command arguments and never store credentials.

To forget a memory, run `agent-memory remove --scope project release-checks`. Removal deletes the selected memory and its generated index entry. Git history can retain earlier versions of synchronised memories.

## Discovery and maintenance

Use `--source` on add or update for a PR link or short description of the origin. Repeat it to append distinct sources. Local-only concepts record a UTC edit time. For linked concepts, audit uses the most recent Git commit affecting the file. The agent decides whether knowledge is worth keeping. Avoid duplicating facts available in code, history or instructions.

```sh
agent-memory list --scope project --type feedback --query release --limit 10 --offset 0
agent-memory audit --scope project --json
```

[Bootstrap](integrations/README.md#session-startup) shares a 4,096-byte budget across scopes. Use `AGENT_MEMORY_BUDGET` or `bootstrap --budget BYTES` to change it. Large scopes get a count and a paging hint when space permits. Audit reports source references, change times, expired or invalid `stale_after` dates, index size and possible duplicates based on matching bodies after whitespace normalisation. It changes nothing.

Set `AGENT_MEMORY_MODE` to `read-write` (default), `read-only` (use the current local snapshot without publishing or refreshing) or `disabled` (skip memory). An unknown role or invalid mode cannot grant access.

## Manual edits and recovery

For manual edits, leave the generated section between the HTML markers alone. Run `agent-memory reindex` after editing concepts, then `agent-memory validate`. An interrupted write may leave an outdated index. Reindexing rebuilds it from the surviving concepts. If the project registry is lost, restore `config.json` from your own backup before reusing project stores.

## Memory location and diagnostics

The default memory home is `~/.agents/agent-memory/`. Set `AGENT_MEMORY_HOME` in each environment that should share the store, or pass `--home PATH` per command. Give each agent only the access it needs.

`agent-memory doctor --json` reports the selected home, Python version, Git executable path (or `null`), access mode and store validation errors. It runs locally without reading agent configuration. The former `skill_installed` and `rule_detected` fields have been removed.

## Choose a version

- **Latest development code** — Run `uv tool install --reinstall --python 3.15 git+https://github.com/edmondchuc/agent-memory.git` to pick up new commits even when the package version is unchanged.
- **Specific release** — Check the [changelog](../CHANGELOG.md) and choose a tag from [GitHub Releases](https://github.com/edmondchuc/agent-memory/releases). To switch releases, repeat the [install command](../README.md#quick-start) with `--reinstall` and replace `0.1.0` after `@` with the new version.
- **Local checkout** — Run `uv tool install --python 3.15 .` from the repository root.

Uninstalling the CLI with `uv tool uninstall agent-memory` leaves your memories intact.
