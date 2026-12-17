# agent-memory

Keep preferences and project decisions in local Markdown files. Coding agents
can use the same command-line tool to recall decisions across sessions.
No plugin, model API or background service is required.

## Quick start

Install with [uv](https://docs.astral.sh/uv/getting-started/installation/)
on Linux or macOS. Requires Python 3.15 or newer.

```sh
uv tool install --python 3.15 agent-memory
agent-memory init
agent-memory doctor
```

If your shell cannot find the command, run `uv tool update-shell` and open a
new terminal. The default memory home is `~/.agents/agent-memory/`. Choose
another directory with `AGENT_MEMORY_HOME` before initialising the store.

## Save and recall a decision

Run these commands in a Git checkout. Outside Git, register the project root
first with `agent-memory project init "$PWD"`.

```sh
agent-memory add --scope project release-checks --type feedback \
  --title 'Release checks' --description 'Test installation offline.' \
  --body 'Before each release, check that the wheel installs offline.'
agent-memory list --scope project
agent-memory get --scope project release-checks
```

Linked Git worktrees share project memories. Use `--scope global` for
preferences that apply across projects. Run `agent-memory --help` to explore
the CLI. Add `--json` for machine-readable output.

## Connect an agent

Installing the CLI leaves your agent configuration unchanged. Instruct the
primary local task owner to run `agent-memory sync --if-linked` before
`agent-memory bootstrap --cwd "$PWD" --role primary` and retrieve relevant
entries with `get`. Skip sync for read-only inspections. If sync fails,
report it and treat local results as potentially stale. Delegated and nested
agents should skip memory access.

Git synchronisation is opt-in. Linking a project can immediately publish
existing memories. Use a dedicated private repository and keep secrets out of
memories. Global memories stay local. Removing a memory does not erase Git
history.

## Upgrade

```sh
uv tool upgrade agent-memory
```

Uninstalling with `uv tool uninstall agent-memory` leaves the store intact.
