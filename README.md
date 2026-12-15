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

Removal deletes the selected concept and its generated entry. Git history can retain earlier versions of synchronised memories. Use `--body -` on add or update to read Markdown from stdin. Keep sensitive text out of command arguments and never store credentials. For manual edits, leave the generated section between the HTML markers alone. Run `agent-memory reindex` after editing concepts, then `agent-memory validate`. An interrupted write may leave an outdated index. Reindexing rebuilds it from the surviving concepts. If the project registry is lost, restore `config.json` from your own backup before reusing project stores.

## Discovery and maintenance

Use `--source` on add or update for a PR link or short description of the origin. Repeat it to append distinct sources. CLI edits record the time of a substantive change in UTC. The agent decides whether knowledge is worth keeping. Avoid duplicating facts available in code, history or instructions.

```sh
agent-memory list --scope project --type feedback --query release --limit 10 --offset 0
agent-memory audit --scope project --json
```

Bootstrap shares a 4,096-byte budget across scopes. Use `AGENT_MEMORY_BUDGET` or `bootstrap --budget BYTES` to change it. Large scopes get a count and a paging hint when space permits. Audit reports source references, change times, expired or invalid `stale_after` dates, index size and possible duplicates based on matching bodies after whitespace normalisation. It changes nothing.

Set `AGENT_MEMORY_MODE` to `read-write` (default), `read-only` (use the current local snapshot without publishing or refreshing) or `disabled` (skip memory). An unknown role or invalid mode cannot grant access.

## Optional Git sync

Use one dedicated private memory repository for your projects. Each linked checkout maps its local ID to a portable directory such as `projects/rdflib/`. Linked worktrees inherit that mapping. Other clones must opt in separately. Global memories, the local registry and machine-specific IDs stay local.

**Linking immediately exchanges existing project concepts.** Review their complete contents before linking. Any private details you put in a concept, including metadata, will travel with it. Anyone with repository read access can read every project. The CLI scopes what it imports and exposes to a task. It uses a temporary bare repository to fetch the current tree, including other project directories, without checking out files.

### Try two independent tasks locally

Run this from the source checkout after `uv sync --locked`. It uses two isolated homes and a disposable bare remote. The source repository and your configured stores are unchanged.

```sh
(
  set -eu
  export PATH="$PWD/.venv/bin:$PATH"
  demo=$(mktemp -d)
  git init --bare -b main "$demo/memory.git"
  for task in a b; do
    git init -b main "$demo/$task"
    export AGENT_MEMORY_HOME="$demo/$task-home"
    agent-memory init
    agent-memory remote add origin "$demo/memory.git"
    agent-memory project link rdflib --cwd "$demo/$task"
  done
  export AGENT_MEMORY_HOME="$demo/a-home"
  agent-memory add --cwd "$demo/a" --scope project review --type feedback \
    --title 'Release review' --description 'Test offline installation.' \
    --source 'User correction' --body 'Test the wheel without network access.'
  export AGENT_MEMORY_HOME="$demo/b-home"
  agent-memory sync --cwd "$demo/b"
  agent-memory get --cwd "$demo/b" --scope project review
)
```

### Checkout identity and task scope

The local registry checks the device and inode of the canonical Git common directory or registered non-Git root. Linked projects also record the identity of the local memory directory. This detects many cases where a path is reused. If the directory identity changes, use a fresh memory home or a different checkout path. Keep the old store intact. For a legacy registry without these fields, verify that the checkout and memory directory are the originals before confirming with `agent-memory project init`. This can reactivate its previous sync link.

Set `AGENT_MEMORY_PROJECT` to the linked remote project key in cloud and scheduled tasks. A home with only one linked project can infer the key. Multiple keys require an explicit selection. Set up and inspect checkout associations outside the restricted task role.

### Configure a real task

Use a dedicated empty repository or the existing memory bundle on `main`. Configure the environment's Git access for fetch and push. Keep credentials out of the remote URL. During setup, with the CLI installed and the target source checkout as the working directory, run the following with your own remote. For non-Git projects, register the root before linking.

```sh
agent-memory init
agent-memory remote add origin "$MEMORY_REPOSITORY_URL"
agent-memory project link rdflib
```

For Codex Cloud, perform setup in a private task home before setting `AGENT_MEMORY_ROLE=cloud` for the task. Ensure each independent task has a fresh project link or a matching store and registry. Install the skill and global instruction as above. The cloud role permits only linked project memory. For scheduled tasks use `AGENT_MEMORY_ROLE=scheduled` with an explicit mode. Delegated or nested sessions must skip access. These declarations guide cooperative agents and cannot enforce filesystem isolation.

### Refresh, recover and resolve conflicts

- Run `agent-memory sync --if-linked` before discovery in read-write sessions. An unlinked project skips sync. Bootstrap itself is always local and read-only. There is no background polling.
- Linked project mutations save locally and immediately try to publish. Manual edits are exchanged on the next sync. A failed push returns a nonzero exit status. Run `agent-memory sync status` to see pending IDs, known conflicts and the last confirmed revision without contacting the remote. If `recovery_pending` is true, the previous exchange still needs confirmation even when the pending list is empty. Retry with `agent-memory sync`. Pending changes in a disposable workspace can be lost if the workspace disappears.
- Independent edits merge automatically. A rejected push retries against the updated remote, up to three attempts in total. Deletion wins over a concurrent edit to an existing memory. The result lists those IDs in `deletions_won`. The losing edit is discarded.
- When two versions differ, compare `agent-memory get --scope project ID` with `agent-memory sync show ID`. Both copies survive until resolution. Edit the local copy to combine them if needed, then review both copies again. Use the `reviewed` token from `sync show` in `agent-memory sync resolve ID --take local --reviewed TOKEN` to publish your copy or choose `--take remote` to accept the remote copy. If either version changes, sync and review again first.

If Git history has been rolled back or a linked directory or its index is missing, sync stops to prevent accidental deletion. Restore the original directory and index or the expected remote history before retrying. If you need a new store, keep the previous one intact and set up a fresh home. Avoid editing files manually during sync. The CLI checks each file again before replacing or deleting it, but other editors do not share its locks.

## Development

```sh
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run ty check
```

The tests run the installed entry point against temporary stores and real Git repositories. For the remaining Codex acceptance checks, use a disposable project and an isolated store. Start a primary session without mentioning memory and check that bootstrap runs. Give a durable project correction. In an independent session in a linked worktree, request a task affected by the correction and verify that the agent applies it. Repeat in a separate clone and verify the correction is absent. Check the CLI calls in delegated, nested, background and resumed sessions separately from any inherited conversation text.

See [SPEC.md](SPEC.md) for the storage profile, setup rule and acceptance criteria.
