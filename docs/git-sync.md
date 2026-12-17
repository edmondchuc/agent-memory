# Share project memories with Git

**Run `agent-memory project link` inside the project whose memories you want to share, or pass its path with `--cwd`.** The folder name you give the command chooses where those memories go in your private memory repository.

## Configure the memory repository once

Use one dedicated private Git repository for your projects. Start with an empty repository or an existing memory bundle on `main`. Make sure Git can fetch and push. Replace `YOUR-USERNAME` and `memories` in the example with the owner and name of your private repository. Keep credentials out of the URL.

After the [quick start](../README.md#quick-start), run this command from any directory, once per memory home. The `origin` here belongs to agent-memory. Your source repository's Git remotes stay unchanged.

```sh
agent-memory remote add origin https://github.com/YOUR-USERNAME/memories.git
```

## Link a project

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

## Refresh and publish

Run `agent-memory sync --if-linked` before discovery in read-write sessions. Bootstrap stays local. Each linked change is committed locally and immediately offered to the remote. Manual edits are committed on the next sync. Git rebases unpublished commits onto `origin/main` and retries rejected pushes up to three attempts. Never edit the clone during sync.

Use `agent-memory sync status --json` to inspect the memory checkout path, last known upstream revision, pending IDs and conflicts offline. Retry a failed publication with `agent-memory sync`. Preserve a disposable workspace until its pending commits reach Git. If the remote history has been rewritten or the checkout is missing, restore the expected history or the original checkout before retrying. A missing linked index also stops sync. Restore it together with any missing files before retrying, or link from a separate home if the original files are unavailable.

## Resolve a conflict

Git can combine compatible edits. Conflicting edits and concurrent deletion and modification need review. The CLI records affected IDs, aborts the automatic rebase and withholds unresolved memories from discovery and retrieval. It stops new edits to that linked project until reconciliation succeeds.

1. Run `agent-memory sync status` from the source project. Open the reported `checkout` directory in a separate shell. Perform the following Git operations there. Leave the source repository alone.
2. Run `git status`. If a rebase is already in progress, inspect it before continuing. If sync reports that a peer removed an independently added memory, inspect `git log -p origin/main..HEAD` and use `git rebase -i --reapply-cherry-picks origin/main`. Drop a commit only if all its changes should be discarded. Edit mixed commits to preserve unrelated changes. A plain replay could restore the deleted memory without a conflict. For other conflicts, run `git rebase --reapply-cherry-picks origin/main`.
3. Inspect `git status`, `git diff` and the affected concepts. During a rebase, stage 2 is the upstream side and stage 3 is the local commit being replayed. Use `git show :2:projects/rdflib/testing.md` and `git show :3:projects/rdflib/testing.md` for a file present on both sides. A deleted side has no entry.
4. Edit the chosen result and use `git add -- PATH`, or use `git rm -- PATH` to confirm removal. Run `git rebase --continue`. Repeat for later commits. To abandon resolution, run `git rebase --abort`. Keep unresolved memories out of use.
5. From the source checkout, run `agent-memory sync` to validate, publish and refresh the index. Check `agent-memory sync status` again. The previous `sync show` and `sync resolve` commands have been retired.

## Upgrade a repository with tracked indexes

Only existing Git users need this procedure. Use a local primary session with your usual Git permissions. Keep a backup of each memory home and the remote before changing formats.

1. Finish pending exchanges and resolve conflicts using the previous version. Stop all old clients, including scheduled tasks. An old client can put generated indexes back into Git.
2. From one configured home, run `agent-memory remote migrate` once for the **whole private repository**. This publishes a normal commit removing tracked indexes and preserving their handwritten text under `notes/` at the corresponding paths. Previous versions remain in Git history. The command refuses malformed indexes or existing destination files.
3. In each participating checkout run `agent-memory project link KEY` with the existing key. The CLI checks the old baseline against Git history and replays local changes from that revision. It keeps the previous local project directory intact. If migration stops, inspect the original files against the remote before retrying. Never delete the registry to bypass a failed check.
4. Verify `agent-memory validate`, `agent-memory sync status` and the linked concepts before resuming scheduled tasks. A fresh home can link directly to the upgraded remote. Handwritten notes in a local index remain local.

## Checkout identity and task scope

The CLI scopes what it imports and exposes to a task. Each linked checkout gets a persistent sparse memory clone under `memory/projects/<local-id>.clone/`. Local sessions and linked source worktrees share it. Each clone checks out just the selected project. Unpublished commits for another project stay in its own clone. The local OKF index stays outside version control.

The local registry checks the device and inode of the canonical Git common directory or registered non-Git root. Linked projects also record the identity of the local memory directory. This detects many cases where a path is reused. If the directory identity changes, use a fresh memory home or a different checkout path. Keep the old store intact. For a legacy registry without these fields, verify that the checkout and memory directory are the originals before confirming with `agent-memory project init`. For links created by older versions, follow the [upgrade procedure](#upgrade-a-repository-with-tracked-indexes).

Set `AGENT_MEMORY_PROJECT` to the linked remote project key in cloud and scheduled tasks. A home with only one linked project can infer the key. Multiple keys require an explicit selection. Set up and inspect checkout associations outside the restricted task role.

For independent cloud tasks, set up a private task home and link the project before setting `AGENT_MEMORY_ROLE=cloud`. For scheduled tasks use `AGENT_MEMORY_ROLE=scheduled` with an explicit mode. Both roles permit only linked project memory. These declarations guide cooperative agents and cannot enforce filesystem isolation.
