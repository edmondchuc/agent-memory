# agent-memory

A local Markdown memory store for coding agents. The CLI works on its own. Codex can discover the store through a user-installed skill and a short global instruction. No plugin, hook, remote service or model call is required by the CLI.

## Try it locally

Use Python 3.15+ with `uv` on Linux or macOS. From this checkout, run the example in a subshell to keep the demo separate from your real memory.

```sh
uv sync --locked
(
  export AGENT_MEMORY_HOME="$(mktemp -d)/store"
  uv run agent-memory init
  uv run agent-memory add --scope project release-checks --type feedback \
    --title 'Release checks' --description 'Test installation offline.' \
    --body 'Before each release, check that the wheel installs offline.'
  uv run agent-memory bootstrap --cwd "$PWD" --role primary
  uv run agent-memory get --scope project release-checks
  uv run agent-memory validate
)
```

Git projects share memory across the checkout and its linked worktrees. A separate clone or a new canonical location gets its own identity. Outside Git, register a root with `agent-memory project init PATH` before saving project memories. The closest registered ancestor wins. Check the current selection with `agent-memory project resolve`.

## Install for Codex

1. From the repository root run `uv tool install .` and confirm that `agent-memory --help` works in your shell.
2. Run `agent-memory init`. The default store is `~/.agents/agent-memory/`. Set `AGENT_MEMORY_HOME` consistently for both your shell and Codex to change it, or use `--home PATH` per command. Ensure the store is writable under your Codex permissions.
3. Install the [skill](skills/agent-memory/SKILL.md) at `~/.agents/skills/agent-memory/SKILL.md`. For a new installation, use the commands below. They stop if that skill directory already exists.

   ```sh
   mkdir -p ~/.agents/skills
   mkdir ~/.agents/skills/agent-memory && cp skills/agent-memory/SKILL.md ~/.agents/skills/agent-memory/
   ```

4. Add the [global instruction in section 8](SPEC.md#8-codex-setup-and-session-behaviour) to the effective Codex home instructions. Leave existing rules in place. Run `agent-memory doctor` and start a fresh interactive session.

`doctor` checks the store and looks for the skill file and a mention of agent-memory in global instructions. It cannot establish whether Codex followed the rule. The CLI accepts the caller's role declaration. An agent can miss the instruction, and a fork can inherit earlier context. Only use memories appropriate to send to the selected model.

To uninstall, remove the added rule and skill and run `uv tool uninstall agent-memory`. The memory directory is independent of those files.

## Manage memories

Use `global` for preferences shared by all projects. Use `project` for decisions that belong to the current checkout. Select a different working directory with `--cwd PATH`.

```sh
agent-memory list --scope project
agent-memory update --scope project release-checks --title 'Offline release checks'
agent-memory get --scope project release-checks --json
agent-memory remove --scope project release-checks
```

Removal permanently deletes the selected concept and its generated entry. Use `--body -` on add or update to read Markdown from stdin. Keep sensitive text out of command arguments and never store credentials. For manual edits, leave the generated section between the HTML markers alone. Run `agent-memory reindex` after editing concepts, then `agent-memory validate`. An interrupted write may leave an outdated index. Reindexing rebuilds it from the surviving concepts. If the project registry is lost, restore `config.json` from your own backup before reusing project stores.

## Development

```sh
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run ty check
```

The tests run the installed entry point against temporary stores and real Git repositories. For the remaining Codex acceptance checks, use a disposable project and an isolated store. Start a primary session without mentioning memory and check that bootstrap runs. Give a durable project correction. In an independent session in a linked worktree, request a task affected by the correction and verify that the agent applies it. Repeat in a separate clone and verify the correction is absent. Check the CLI calls in delegated, nested, background and resumed sessions separately from any inherited conversation text.

See [SPEC.md](SPEC.md) for the storage profile, setup rule and acceptance criteria.
