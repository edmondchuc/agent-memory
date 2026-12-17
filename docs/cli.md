# CLI reference

[Install the CLI](../README.md#quick-start) first. Use `agent-memory --help` to list commands or add `--help` to any command for its options.

## Select a project

Run project commands inside the checkout you want to use. Pass `--cwd PATH` to select a different working directory.

Git projects share memory across the checkout and its linked worktrees. A separate clone or a new canonical location gets its own identity. Outside Git, register a root with `agent-memory project init PATH` before saving project memories. The closest registered ancestor wins. Check the current selection with `agent-memory project resolve`.

Bootstrap returns no entries outside a project. Memory commands such as `add` and `get` require a Git checkout or a registered directory. Keep personal preferences in your agent's user instructions.

## Switching from 0.1.0

Stop clients using 0.1.0 and back up the memory home, including unpublished Git commits. Upgrade the CLI from any directory.

```sh
uv tool install --reinstall --python 3.15 git+https://github.com/edmondchuc/agent-memory.git@0.2.0
```

Choose a memory home.

- **Existing projects** — Move the old `memory/global/` directory outside the memory bundle and keep it as a private backup. Run `agent-memory reindex` to rebuild generated links. Validation flags any remaining global directory as unregistered.
- **Fresh start** — Set `AGENT_MEMORY_HOME` to a new directory in your shell and agent environment, then run `agent-memory init`. Reconnect any Git projects you want to share in the new home.

Run `agent-memory doctor` to verify your store. Continue with [step 2 of the quick start](../README.md#2-tell-your-agent-to-use-memory).

The new CLI never imports old global notes. Review them yourself before adding any preferences to your agent's instructions. Update any installed skill copies as well. Remove `--scope project` from project commands. Retire any global commands instead of redirecting them to a project. Audit JSON no longer includes `scope`.

## Save and retrieve memories

All commands below operate on the project selected by the working directory. In a [linked project](git-sync.md), changes are committed and offered to the remote immediately.

```sh
agent-memory add release-checks --type feedback \
  --title 'Release checks' --description 'Test installation offline.' \
  --body 'Before each release, check that the wheel installs offline.'
agent-memory list
agent-memory get release-checks
agent-memory update release-checks --title 'Offline release checks'
agent-memory get release-checks --json
```

Use `--body -` on add or update to read Markdown from stdin. Keep sensitive text out of command arguments and never store credentials.

To forget a memory, run `agent-memory remove release-checks`. Removal deletes the selected memory and its generated index entry. Git history can retain earlier versions of synchronised memories.

## Discovery and maintenance

Use `--source` on add or update for a PR link or short description of the origin. Repeat it to append distinct sources. Local-only concepts record a UTC edit time. For linked concepts, audit uses the most recent Git commit affecting the file. The agent decides whether knowledge is worth keeping. Avoid duplicating facts available in code, history or instructions.

```sh
agent-memory list --type feedback --query release --limit 10 --offset 0
agent-memory audit --json
```

[Bootstrap](integrations/README.md#session-startup) has a 4,096-byte budget for the current project. Use `AGENT_MEMORY_BUDGET` or `bootstrap --budget BYTES` to change it. Large indexes get a count and a paging hint when space permits. Audit reports source references, change times, expired or invalid `stale_after` dates, index size and possible duplicates based on matching bodies after whitespace normalisation. It changes nothing.

Set `AGENT_MEMORY_MODE` to `read-write` (default), `read-only` (use the current local snapshot without publishing or refreshing) or `disabled` (skip memory). An unknown role or invalid mode cannot grant access.

## Manual edits and recovery

For manual edits, leave the generated section between the HTML markers alone. Run `agent-memory reindex` after editing concepts, then `agent-memory validate`. An interrupted write may leave an outdated index. Reindexing rebuilds it from the surviving concepts. If the project registry is lost, restore `config.json` from your own backup before reusing project stores.

## Memory location and diagnostics

The default memory home is `~/.agents/agent-memory/`. Set `AGENT_MEMORY_HOME` in each environment that should share the store, or pass `--home PATH` per command. Give each agent only the access it needs.

`agent-memory doctor --json` reports the selected home, Python version, Git executable path (or `null`), access mode and store validation errors. It runs locally without reading agent configuration.

## Choose a version

- **GitHub default branch** — Run `uv tool install --reinstall --python 3.15 git+https://github.com/edmondchuc/agent-memory.git` to pick up new commits even when the package version is unchanged.
- **Specific release** — Check the [changelog](../CHANGELOG.md) and choose a tag from [GitHub Releases](https://github.com/edmondchuc/agent-memory/releases). To switch releases, replace `TAG` with the exact tag in `uv tool install --reinstall --python 3.15 git+https://github.com/edmondchuc/agent-memory.git@TAG`. Release 0.1.0 uses the previous storage layout and CLI.
- **Local checkout** — Run `uv tool install --python 3.15 .` from the repository root.

Uninstalling the CLI with `uv tool uninstall agent-memory` leaves your memories intact.
