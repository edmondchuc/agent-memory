# agent-memory

A local-first Markdown memory store for coding agents. Use the CLI directly or connect it to an agent that can run shell commands. Agents using the same memory home and project can share decisions and corrections across sessions, even when they use different harnesses.

Local use requires no plugin, hook, remote service or model call. [Git sync](#optional-git-sync) is optional and enabled per project.

## Quick start

### Install the CLI

You'll need [uv](https://docs.astral.sh/uv/getting-started/installation/) and Git on Linux or macOS. The CLI requires Python 3.15 or newer. Run these commands from any directory to install [release 0.1.0](https://github.com/edmondchuc/agent-memory/releases/tag/0.1.0) and check your store.

```sh
uv tool install --python 3.15 git+https://github.com/edmondchuc/agent-memory.git@0.1.0
agent-memory init
agent-memory doctor
```

If your shell cannot find `agent-memory`, run `uv tool update-shell` and open a new terminal. `doctor` should print `Store is valid.` You can now [connect an agent](#connect-an-agent) or use the CLI directly. Run `agent-memory --help` to see all commands.

### Choose a version

- **Latest development code** — Run `uv tool install --reinstall --python 3.15 git+https://github.com/edmondchuc/agent-memory.git` to pick up new commits even when the package version is unchanged.
- **Specific release** — Check the [changelog](CHANGELOG.md) and choose a tag from [GitHub Releases](https://github.com/edmondchuc/agent-memory/releases). To switch releases, repeat the install command with `--reinstall` and replace `0.1.0` after `@` with the new version.
- **Local checkout** — Run `uv tool install --python 3.15 .` from the repository root.

### Memory location and diagnostics

The default memory home is `~/.agents/agent-memory/`. Set `AGENT_MEMORY_HOME` in each environment that should share the store, or pass `--home PATH` per command. Give each agent only the access it needs.

`agent-memory doctor --json` reports the selected home, Python version, Git executable path (or `null`), access mode and store validation errors. It runs locally without reading agent configuration. The former `skill_installed` and `rule_detected` fields have been removed. Uninstalling the CLI with `uv tool uninstall agent-memory` leaves your memories intact.

### Try it locally

From any Git checkout, save and retrieve a project memory in a temporary store. The subshell keeps the demo separate from your real memories.

```sh
(
  export AGENT_MEMORY_HOME="$(mktemp -d)/store"
  agent-memory init
  agent-memory add --scope project release-checks --type feedback \
    --title 'Release checks' --description 'Test installation offline.' \
    --body 'Before each release, check that the wheel installs offline.'
  agent-memory bootstrap --cwd "$PWD" --role primary
  agent-memory get --scope project release-checks
  agent-memory validate
)
```

Git projects share memory across the checkout and its linked worktrees. A separate clone or a new canonical location gets its own identity. Outside Git, register a root with `agent-memory project init PATH` before saving project memories. The closest registered ancestor wins. Check the current selection with `agent-memory project resolve`.

## Connect an agent

See the [integration guides](docs/integrations/README.md) for setup and verification. If your agent supports skills, install the [shared skill](skills/agent-memory/SKILL.md) using its normal mechanism. Otherwise, use the same workflow from the agent's instructions or call the CLI directly.

In a primary local read-write session, run these commands in the target project. **For read-only inspection, skip the first command.** Sync can publish pending edits. It also fetches corrections and deletions even when you have no local changes to share.

```sh
agent-memory sync --if-linked
agent-memory bootstrap --cwd "$PWD" --role primary
```

If sync fails, report the failure and continue with local bootstrap. Treat the available memories as potentially stale. Bootstrap returns scoped listings or pointers. Read only the relevant concepts with `get`.

The task owner handles retrieval and updates. Delegated or nested agents should skip memory access. Roles are caller declarations and a child can inherit earlier conversation context. Only use memories appropriate to share with the selected model.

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

Use `--source` on add or update for a PR link or short description of the origin. Repeat it to append distinct sources. Local-only concepts record a UTC edit time. For linked concepts, audit uses the most recent Git commit affecting the file. The agent decides whether knowledge is worth keeping. Avoid duplicating facts available in code, history or instructions.

```sh
agent-memory list --scope project --type feedback --query release --limit 10 --offset 0
agent-memory audit --scope project --json
```

Bootstrap shares a 4,096-byte budget across scopes. Use `AGENT_MEMORY_BUDGET` or `bootstrap --budget BYTES` to change it. Large scopes get a count and a paging hint when space permits. Audit reports source references, change times, expired or invalid `stale_after` dates, index size and possible duplicates based on matching bodies after whitespace normalisation. It changes nothing.

Set `AGENT_MEMORY_MODE` to `read-write` (default), `read-only` (use the current local snapshot without publishing or refreshing) or `disabled` (skip memory). An unknown role or invalid mode cannot grant access.

## Optional Git sync

**Run `agent-memory project link` inside the project whose memories you want to share, or pass its path with `--cwd`.** The folder name you give the command chooses where those memories go in your private memory repository.

### Configure the memory repository once

Use one dedicated private Git repository for your projects. Start with an empty repository or an existing memory bundle on `main`. Make sure Git can fetch and push. Set `MEMORY_REPOSITORY_URL` to the repository's Git URL without embedded credentials.

Run these commands from any directory, once per memory home. Skip `init` if you already ran it during installation. The `origin` here belongs to agent-memory. Your source repository's Git remotes stay unchanged.

```sh
agent-memory init
agent-memory remote add origin "$MEMORY_REPOSITORY_URL"
```

### Link a project

Suppose your RDFLib checkout is at `~/projects/me/rdflib`. **The current directory selects the local project.** The argument `rdflib` selects the folder `projects/rdflib/` in your memory repository. Running the command inside a different checkout would link that project to the same folder.

**Linking immediately exchanges existing project memories.** Review their contents and metadata first. Anyone with read access to the memory repository can read every project in it. Global memories stay local.

Choose one of these two equivalent ways to link RDFLib.

**From inside the RDFLib checkout** (including a subdirectory)

```sh
cd ~/projects/me/rdflib && agent-memory project link rdflib
agent-memory sync status
```

**From anywhere**, specify the checkout with `--cwd` on each command.

```sh
agent-memory project link rdflib --cwd ~/projects/me/rdflib
agent-memory sync status --cwd ~/projects/me/rdflib
```

Look for `linked: rdflib` in the status output. Linked Git worktrees share this setting. Link each independent clone separately. For a non-Git project, register its root with `agent-memory project init PATH` before linking.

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

The CLI scopes what it imports and exposes to a task. Each linked checkout gets a persistent sparse memory clone under `memory/projects/<local-id>.clone/`. Local sessions and linked source worktrees share it. Each clone checks out just the selected project. Unpublished commits for another project stay in its own clone. The local OKF index stays outside version control.

The local registry checks the device and inode of the canonical Git common directory or registered non-Git root. Linked projects also record the identity of the local memory directory. This detects many cases where a path is reused. If the directory identity changes, use a fresh memory home or a different checkout path. Keep the old store intact. For a legacy registry without these fields, verify that the checkout and memory directory are the originals before confirming with `agent-memory project init`. For links created by older versions, follow the upgrade procedure below.

Set `AGENT_MEMORY_PROJECT` to the linked remote project key in cloud and scheduled tasks. A home with only one linked project can infer the key. Multiple keys require an explicit selection. Set up and inspect checkout associations outside the restricted task role.

For independent cloud tasks, set up a private task home and link the project before setting `AGENT_MEMORY_ROLE=cloud`. For scheduled tasks use `AGENT_MEMORY_ROLE=scheduled` with an explicit mode. Both roles permit only linked project memory. These declarations guide cooperative agents and cannot enforce filesystem isolation.

### Refresh and publish

Run `agent-memory sync --if-linked` before discovery in read-write sessions. Bootstrap stays local. Each linked change is committed locally and immediately offered to the remote. Manual edits are committed on the next sync. Git rebases unpublished commits onto `origin/main` and retries rejected pushes up to three attempts. Never edit the clone during sync.

Use `agent-memory sync status --json` to inspect the memory checkout path, last known upstream revision, pending IDs and conflicts offline. Retry a failed publication with `agent-memory sync`. Preserve a disposable workspace until its pending commits reach Git. If the remote history has been rewritten or the checkout is missing, restore the expected history or the original checkout before retrying. A missing linked index also stops sync. Restore it together with any missing files before retrying, or link from a separate home if the original files are unavailable.

### Resolve a conflict

Git can combine compatible edits. Conflicting edits and concurrent deletion and modification need review. The CLI records affected IDs, aborts the automatic rebase and withholds unresolved memories from discovery and retrieval. It stops new edits to that linked project until reconciliation succeeds.

1. Run `agent-memory sync status` from the source project. Open the reported `checkout` directory in a separate shell. Perform the following Git operations there. Leave the source repository alone.
2. Run `git status`. If a rebase is already in progress, inspect it before continuing. If sync reports that a peer removed an independently added memory, inspect `git log -p origin/main..HEAD` and use `git rebase -i --reapply-cherry-picks origin/main`. Drop a commit only if all its changes should be discarded. Edit mixed commits to preserve unrelated changes. A plain replay could restore the deleted memory without a conflict. For other conflicts, run `git rebase --reapply-cherry-picks origin/main`.
3. Inspect `git status`, `git diff` and the affected concepts. During a rebase, stage 2 is the upstream side and stage 3 is the local commit being replayed. Use `git show :2:projects/rdflib/testing.md` and `git show :3:projects/rdflib/testing.md` for a file present on both sides. A deleted side has no entry.
4. Edit the chosen result and use `git add -- PATH`, or use `git rm -- PATH` to confirm removal. Run `git rebase --continue`. Repeat for later commits. To abandon resolution, run `git rebase --abort`. Keep unresolved memories out of use.
5. From the source checkout, run `agent-memory sync` to validate, publish and refresh the index. Check `agent-memory sync status` again. The previous `sync show` and `sync resolve` commands have been retired.

### Upgrade a repository with tracked indexes

Only existing Git users need this procedure. Use a local primary session with your usual Git permissions. Keep a backup of each memory home and the remote before changing formats.

1. Finish pending exchanges and resolve conflicts using the previous version. Stop all old clients, including scheduled tasks. An old client can put generated indexes back into Git.
2. From one configured home, run `agent-memory remote migrate` once for the **whole private repository**. This publishes a normal commit removing tracked indexes and preserving their handwritten text under `notes/` at the corresponding paths. Previous versions remain in Git history. The command refuses malformed indexes or existing destination files.
3. In each participating checkout run `agent-memory project link KEY` with the existing key. The CLI checks the old baseline against Git history and replays local changes from that revision. It keeps the previous local project directory intact. If migration stops, inspect the original files against the remote before retrying. Never delete the registry to bypass a failed check.
4. Verify `agent-memory validate`, `agent-memory sync status` and the linked concepts before resuming scheduled tasks. A fresh home can link directly to the upgraded remote. Handwritten notes in a local index remain local.

## Development

```sh
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run ty check
```

The tests run the installed entry point against temporary stores and real Git repositories. Verify each integration in fresh sessions using its guide. The CLI test suite runs independently of any agent harness.

See [SPEC.md](SPEC.md) for the storage profile, session workflow and acceptance criteria.
The [release guide](docs/releasing.md) covers testing, tagging and publishing the CLI on GitHub.
