# Changelog

## Unreleased

### Breaking changes

- Memories belong exclusively to the current project. Personal preferences
  belong in user instructions. The CLI no longer supports `--scope`, and
  audit JSON no longer has a `scope` field.
- Existing global files are left untouched and never imported. Before using
  an old home, [prepare your store and update your agent instructions](docs/cli.md#switching-from-010).

## 0.1.0 - 2026-12-17

The first release of agent-memory lets coding agents recall preferences and
project decisions across sessions. Memories live in local Markdown files
that you can read and edit directly.

### Highlights

- Keep global preferences separate from project decisions. Linked Git
  worktrees share the same project memory.
- Discover relevant entries with a bounded startup summary, then retrieve
  the details on demand. Use JSON output for scripts and agent integrations.
- Share selected projects between local and cloud tasks through a private
  Git repository. Global memories stay local. Conflicting entries are
  withheld until you resolve them.
- Check the store with `doctor`, inspect entries with `audit`, and rebuild
  generated indexes with `reindex`.

### Install

On Linux or macOS with Git and [uv](https://docs.astral.sh/uv/), run

```sh
uv tool install --python 3.15 git+https://github.com/edmondchuc/agent-memory.git@0.1.0
agent-memory init
agent-memory doctor
```

Requires Python 3.15 or newer. See the [quick start](https://github.com/edmondchuc/agent-memory/blob/0.1.0/README.md#quick-start)
to save your first memory and connect an agent.

### Upgrading from a development checkout

If your memory repository tracks generated indexes, follow the
[migration guide](https://github.com/edmondchuc/agent-memory/blob/0.1.0/README.md#upgrade-a-repository-with-tracked-indexes)
before resuming sync. New installations can skip migration.
