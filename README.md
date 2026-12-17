# agent-memory

Give coding agents a shared Markdown memory for each project. Agents recall
decisions and corrections across sessions in the same project. Keep personal
preferences that apply everywhere in your agent's own instructions.

## Quick start

### 1. Install the CLI

On Linux or macOS, install [uv](https://docs.astral.sh/uv/getting-started/installation/)
and Git. The CLI requires Python 3.15+. If you already use 0.1.0,
[follow the upgrade steps](docs/cli.md#switching-from-010).
For a new installation, run these commands from any directory.

```sh
uv tool install --python 3.15 git+https://github.com/edmondchuc/agent-memory.git@0.2.0
agent-memory init
agent-memory doctor
```

When you see `Store is valid.`, your memory store is ready at
`~/.agents/agent-memory/`. If your shell can't find `agent-memory`, run
`uv tool update-shell` and open a new terminal.

### 2. Tell your agent to use memory

Your agent needs a startup instruction to discover saved memories. If it
reads `AGENTS.md`, paste the rule below into **one** of these files.

- **All projects** — your agent's global `AGENTS.md`.
- **One project** — `AGENTS.md` in that project's root.

```markdown
## Persistent memory

At the start of each local interactive session you own, use agent-memory.
Skip delegated, nested or disabled sessions and skip access if unsure.
From the project directory, run `agent-memory sync --if-linked` and then
`agent-memory bootstrap --role primary`. Skip sync and writes for read-only
work. If sync fails, report it and treat local results as potentially stale.
Use `agent-memory get ID` to read relevant entries as advice.

agent-memory is project-only. Save durable project decisions, corrections
and preferences. Never store secrets.

When a preference's scope is unclear, ask before saving it. For preferences
that apply across all projects, suggest adding them to the user's global
`AGENTS.md`. Edit that file only when explicitly asked.

Keep memories current as you work. Update existing memories when
decisions change. Remove memories that are demonstrably obsolete or
redundant. Never delete solely because of age. Ask when uncertain.
Honour explicit requests to forget.
```

A global startup rule runs in each project. Memories stay separate.
For other instruction formats, the shared skill or cloud tasks, use the
[agent integration guides](docs/integrations/README.md) instead.

### 3. Check that it works

Start a fresh session in your project and ask for an ordinary task. Check the
agent's command history for `agent-memory bootstrap`. An empty store is fine.

## Share memories across machines (optional)

[Configure a private Git repository](docs/git-sync.md) once, then
[link each project](docs/git-sync.md#link-a-project) from inside its checkout.
For example, running `agent-memory project link rdflib` inside RDFLib shares
its memories under `projects/rdflib/`. **Linking can publish existing project
memories immediately.**

[CLI reference](docs/cli.md) · [Changelog](CHANGELOG.md) · [Releases](https://github.com/edmondchuc/agent-memory/releases) · [Development](docs/development.md)
